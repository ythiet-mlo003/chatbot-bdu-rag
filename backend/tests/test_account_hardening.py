"""Authentication, migration, profile and device session regression tests; isolated SQLite only."""
import hashlib
import os
import sqlite3
from datetime import datetime
import pytest

PASSWORD='A-strong-local-passphrase!'
NEW_PASSWORD='A-different-long-passphrase!'
ADMIN_PASSWORD='Test-only-Admin-2026!'


def register(client, username='new_user', **changes):
    payload={'username':username,'email':f'{username}@example.org','display_name':'Người dùng thử','password':PASSWORD,'remember_me':False}
    payload.update(changes)
    return client.post('/api/v1/auth/register',json=payload)


def login(client, username, password=PASSWORD, remember=False):
    return client.post('/api/v1/auth/login',json={'username':username,'password':password,'remember_me':remember})


def headers(token):
    return {'Authorization':'Bearer '+token}


def test_registration_login_and_logout(app_client):
    res=register(app_client); assert res.status_code==200,res.text
    data=res.json(); token=data['token']; assert data['user']['role']=='student' and 'password_hash' not in data['user']
    assert login(app_client,'NEW_USER').status_code==200
    assert login(app_client,'NEW_USER@EXAMPLE.ORG').status_code==200
    assert register(app_client,'NEW_USER').status_code==400
    assert register(app_client,'other_user',email='New_User@example.org').status_code==400
    assert app_client.get('/api/v1/auth/me',headers=headers(token)).status_code==200
    assert app_client.post('/api/v1/auth/logout',headers=headers(token)).status_code==200
    assert app_client.get('/api/v1/auth/me',headers=headers(token)).status_code==401


def test_validation_and_registration_toggle(app_client):
    assert register(app_client,password='1234').status_code==422
    assert register(app_client,'abc12').status_code==422
    assert register(app_client,'invalid@user').status_code==400
    assert register(app_client,'bademail',email='foo@bar').status_code==400
    assert register(app_client,'blankname',display_name='    ').status_code==400
    admin=login(app_client,'admin',ADMIN_PASSWORD).json()['token']
    assert app_client.put('/api/v1/admin/config',headers=headers(admin),json={'allow_registration':False}).status_code==200
    assert register(app_client,'blocked').status_code==403


def test_google_email_only_is_disabled(app_client):
    res=app_client.post('/api/v1/auth/google',json={'email':'admin@bdu.edu.vn','display_name':'Admin'})
    assert res.status_code==503 and 'token' not in res.json()
    assert app_client.get('/api/v1/config').json()['allow_google_login'] is False
    admin=login(app_client,'admin',ADMIN_PASSWORD).json()['token']
    assert app_client.put('/api/v1/admin/config',headers=headers(admin),json={'allow_google_login':True}).status_code==400


def test_remember_me_expiry(app_client):
    token=register(app_client).json()['token']
    token2=login(app_client,'new_user',remember=True).json()['token']
    sessions=app_client.get('/api/v1/auth/sessions',headers=headers(token)).json()['sessions']
    assert len(sessions)==2 and sum(s['is_current'] for s in sessions)==1
    for s in sessions:
        delta=datetime.fromisoformat(s['expires_at'])-datetime.fromisoformat(s['created_at'])
        assert delta.total_seconds()==(30*86400 if s['remember_me'] else 12*3600)
    assert app_client.get('/api/v1/auth/me',headers=headers(token2)).status_code==200


def test_profile_validation_and_role_isolation(app_client):
    token=register(app_client).json()['token']; h=headers(token)
    url='/api/v1/auth/profile'
    res=app_client.put(url,headers=h,json={'display_name':'  Nguyễn A  ','theme_preset':'sakura','theme_opacity':50,'avatar':'preset:rose','role':'admin','student_id':'fake'})
    assert res.status_code==200,res.text
    u=res.json()['user']; assert u['display_name']=='Nguyễn A' and u['role']=='student' and not u['student_id'] and u['theme_preset']=='sakura'
    for payload in ({'email':'else@example.org'},{'avatar':'https://example.org/track'},{'avatar':'data:image/png;base64,AAAA'},{'theme_preset':'bad'},{'display_name':'   '}):
        assert app_client.put(url,headers=h,json=payload).status_code==400,payload
    assert app_client.put(url,json={'display_name':'Unauthorized'}).status_code==401


def test_password_change_revokes_other_devices(app_client):
    token=register(app_client).json()['token']; other=login(app_client,'new_user').json()['token']
    url='/api/v1/auth/profile';h=headers(token)
    assert app_client.put(url,headers=h,json={'old_password':'wrong','new_password':NEW_PASSWORD}).status_code==400
    assert app_client.put(url,headers=h,json={'old_password':PASSWORD,'new_password':'1234'}).status_code==400
    assert app_client.put(url,headers=h,json={'old_password':PASSWORD,'new_password':NEW_PASSWORD}).status_code==200
    assert app_client.get('/api/v1/auth/me',headers=h).status_code==200
    assert app_client.get('/api/v1/auth/me',headers=headers(other)).status_code==401
    assert login(app_client,'new_user').status_code==401
    assert login(app_client,'new_user',NEW_PASSWORD).status_code==200


def test_sessions_cannot_revoke_other_account_or_current(app_client):
    a=register(app_client,'alice_user').json()['token']; a2=login(app_client,'alice_user').json()['token']; b=register(app_client,'bob_user').json()['token']
    prefix=app_client.get('/api/v1/auth/sessions',headers=headers(b)).json()['sessions'][0]['session_prefix']
    assert app_client.delete('/api/v1/auth/sessions/'+prefix,headers=headers(a)).status_code==404
    sessions=app_client.get('/api/v1/auth/sessions',headers=headers(a)).json()['sessions']
    for s in sessions:
        res=app_client.delete('/api/v1/auth/sessions/'+s['session_prefix'],headers=headers(a))
        assert res.status_code==(404 if s['is_current'] else 200)
    assert app_client.get('/api/v1/auth/me',headers=headers(a2)).status_code==401
    assert app_client.get('/api/v1/auth/me',headers=headers(b)).status_code==200
    a3=login(app_client,'alice_user').json()['token']
    assert app_client.post('/api/v1/auth/sessions/revoke-others',headers=headers(a)).json()['revoked_count']==1
    assert app_client.get('/api/v1/auth/me',headers=headers(a3)).status_code==401


def test_admin_reset_requires_explicit_strong_password(app_client):
    token=register(app_client).json(); user=token['user']; admin=login(app_client,'admin',ADMIN_PASSWORD).json()['token']
    url=f'/api/v1/admin/users/{user["id"]}/reset-password'
    assert app_client.post(url,headers=headers(admin),json={}).status_code==422
    assert app_client.post(url,headers=headers(admin),json={'new_password':'1234'}).status_code==422
    assert app_client.post(url,headers=headers(token['token']),json={'new_password':NEW_PASSWORD}).status_code==403
    assert app_client.post(url,headers=headers(admin),json={'new_password':NEW_PASSWORD}).status_code==200
    assert app_client.get('/api/v1/auth/me',headers=headers(token['token'])).status_code==401
    assert login(app_client,'new_user',NEW_PASSWORD).status_code==200


def test_rate_limit_shared_database(app_client):
    for _ in range(12):
        assert login(app_client,'nonexistent','wrong').status_code==401
    resp=login(app_client,'NONEXISTENT','wrong')
    assert resp.status_code==429 and int(resp.headers['Retry-After'])>0


def test_legacy_hash_compatible_and_upgraded(app_client):
    from backend.database.sqlite_connection import db_session
    from backend.core.security_auth import verify_password
    token=register(app_client).json();uid=token['user']['id']
    salt='legacy-salt'
    old=salt+'$'+hashlib.pbkdf2_hmac('sha256',PASSWORD.encode(),salt.encode(),120_000).hex()
    assert verify_password(PASSWORD,old)
    with db_session(write=True) as conn: conn.execute('UPDATE users SET password_hash=? WHERE id=?',(old,uid))
    assert login(app_client,'new_user').status_code==200
    with db_session() as conn: assert conn.execute('SELECT password_hash FROM users WHERE id=?',(uid,)).fetchone()[0].startswith('pbkdf2_sha256$600000$')


def test_one_time_security_migration_preserves_accounts(app_client):
    from backend.database.sqlite_connection import db_session
    from backend.database.migrations import run_migrations,MIGRATION_ACCOUNT_KEY
    from backend.core.security_auth import hash_password
    result=register(app_client,'old_google').json(); uid=result['user']['id'];token=result['token']
    admin=login(app_client,'admin',ADMIN_PASSWORD).json()['token']
    with db_session(write=True) as conn:
        conn.execute('UPDATE users SET auth_provider="google" WHERE id=?',(uid,))
        conn.execute('UPDATE users SET password_hash=? WHERE username="admin"',(hash_password('1234'),))
        conn.execute('DELETE FROM schema_migrations WHERE migration_key=?',(MIGRATION_ACCOUNT_KEY,))
    run_migrations()
    assert app_client.get('/api/v1/auth/me',headers=headers(token)).status_code==401
    assert app_client.get('/api/v1/auth/me',headers=headers(admin)).status_code==401
    assert login(app_client,'admin','1234').status_code==401
    new=login(app_client,'admin',ADMIN_PASSWORD).json()['token']
    with db_session() as conn:
        u=conn.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone(); assert u and not u['is_active']
    run_migrations()
    assert app_client.get('/api/v1/auth/me',headers=headers(new)).status_code==200


def test_sensitive_response_redaction_and_cache(app_client):
    short='not-safe'
    bad=register(app_client,password=short)
    assert bad.status_code==422 and short not in bad.text
    assert bad.headers['Cache-Control']=='no-store'
    res=register(app_client)
    assert res.headers['Cache-Control']=='no-store'
    admin=login(app_client,'admin',ADMIN_PASSWORD).json()
    url=f'/api/v1/admin/users/{admin["user"]["id"]}/reset-password'
    assert app_client.post(url,headers=headers(admin['token']),json={'new_password':NEW_PASSWORD}).status_code==400


def test_fresh_database_has_no_public_demo_account(isolated_env, monkeypatch):
    from backend.database.migrations import run_migrations
    from backend.database.sqlite_connection import db_session
    from backend.core.security_auth import verify_password
    monkeypatch.delenv('BDU_INITIAL_ADMIN_PASSWORD')
    with pytest.raises(RuntimeError, match='BDU_INITIAL_ADMIN_PASSWORD'):
        run_migrations()
    monkeypatch.setenv('BDU_INITIAL_ADMIN_PASSWORD',ADMIN_PASSWORD)
    run_migrations()
    with db_session() as conn:
        rows=conn.execute('SELECT * FROM users').fetchall()
        assert len(rows)==1 and rows[0]['username']=='admin'
        assert verify_password(ADMIN_PASSWORD,rows[0]['password_hash'])
        assert not verify_password('1234',rows[0]['password_hash'])


def test_valid_cropped_avatar(app_client):
    import base64, io
    from PIL import Image
    token=register(app_client).json()['token']
    f=io.BytesIO();Image.new('RGB',(64,64),'#3388aa').save(f,format='JPEG')
    avatar='data:image/jpeg;base64,'+base64.b64encode(f.getvalue()).decode()
    result=app_client.put('/api/v1/auth/profile',headers=headers(token),json={'avatar':avatar})
    assert result.status_code==200 and result.json()['user']['avatar']==avatar
    wrong=avatar.replace('image/jpeg','image/png',1)
    assert app_client.put('/api/v1/auth/profile',headers=headers(token),json={'avatar':wrong}).status_code==400
