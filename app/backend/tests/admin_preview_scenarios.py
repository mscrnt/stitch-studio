"""An admin can inspect the member view, without a write-capable sign-in."""
import unittest
from fastapi.testclient import TestClient
from app.main import app
from app.core.database import database
from app.backups import archive
from project_scenarios import Household,new_id


class Preview(Household):
    def grant(self):
        user=self.ok(self.ana.get('/api/auth/me'))
        return self.ok(self.admin.post('/api/admin/users/'+user['id']+'/preview'))

    def tables(self):
        with database() as conn:
            names=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name<>'admin_previews'")]
            return {name:[tuple(r) for r in conn.execute('SELECT * FROM "'+name+'" ORDER BY rowid')] for name in names}

    def test_preview_reads_the_target_and_refuses_writes_before_any_body_or_provider_work(self):
        target=self.ok(self.ana.get('/api/auth/me'))['id']
        for client in (self.ana,self.ben,TestClient(app)):
            self.assertIn(client.post('/api/admin/users/'+target+'/preview').status_code,(401,403))
        recipe=self.pattern(title='A private preview pattern')
        self.assertEqual(self.admin.get('/api/recipes/'+recipe).status_code,404)
        given=self.grant();client=TestClient(app,headers={'X-Session-Token':given['token']})
        me=self.ok(client.get('/api/auth/me'));self.assertEqual(me['id'],target);self.assertTrue(me['preview'])
        self.assertEqual(me['preview']['id'],given['id'])
        self.assertEqual(self.ok(client.get('/api/recipes/'+recipe))['title'],'A private preview pattern')
        # Query authentication is also used for the app's image/PDF elements.
        file=TestClient(app).get('/api/recipes/'+recipe+'/pdf',params={'token':given['token']})
        self.assertEqual(file.status_code,200);self.assertTrue(file.content.startswith(b'%PDF'))
        self.assertEqual(file.headers['cache-control'],'no-store')
        self.assertEqual(client.get('/api/auth/me',headers={'X-Stitch-User':'another'}).status_code,401)
        # An account from before with no profile row: reading its social pages in a preview makes none.
        with database(write=True) as conn:conn.execute('DELETE FROM social_profiles WHERE user_id=?',(target,))
        before=self.tables()
        self.assertIsNone(self.ok(client.get('/api/social/me'))['profile'])
        self.ok(client.get('/api/social/timeline'))
        for method,path,body in [('PUT','/api/social/me',{'version':0,'name':'x','bio':'','visibility':'members'}),
            ('PUT','/api/social/me/state',{'state':'on'}),('POST','/api/social/me/delete',{'id':'x'*22}),('PUT','/api/auth/settings',{'theme':'dark'}),('DELETE','/api/recipes/'+recipe,None),
            ('POST','/api/pattern-authoring',{}),('POST','/api/import-ai/attempts',{}),('POST','/api/auth/login',{}),
            ('POST','/api/auth/logout',None),('POST','/api/social/posts',{}),('POST','/api/projects',{}),
            ('POST','/api/admin/users/'+target+'/preview',{}),('GET','/api/auth/2fa/setup',None)]:
            response=client.request(method,path,json=body)
            self.refused(response,403,'preview_read_only')
        self.assertEqual(self.tables(),before,'a preview must not change account, pattern, project, social or AI data')
        with database(write=True) as conn:
            conn.execute("INSERT INTO social_profiles (user_id,public_id,display_name,bio,visibility,state,created_at,updated_at) "
                         "VALUES (?,lower(hex(randomblob(11))),NULL,'','members','on','2026-12-01','2026-12-01')",(target,))
        self.ok(client.post('/api/auth/end-preview'))
        self.assertEqual(client.get('/api/auth/me').status_code,401)
        self.assertTrue(self.ok(self.admin.get('/api/auth/me'))['is_admin'])
        self.assertEqual(self.ok(self.ana.get('/api/auth/me'))['id'],target)

    def test_preview_rechecks_both_accounts_parent_session_expiry_and_backup_sanitising(self):
        target=self.ok(self.ana.get('/api/auth/me'))['id'];actor=self.ok(self.admin.get('/api/auth/me'))['id']
        given=self.grant();client=TestClient(app,headers={'X-Session-Token':given['token']})
        for sql,args,undo,back in [
            ('UPDATE users SET disabled_at=? WHERE id=?',('2026-12-21',target),'UPDATE users SET disabled_at=NULL WHERE id=?',(target,)),
            ('UPDATE users SET is_admin=0 WHERE id=?',(actor,),'UPDATE users SET is_admin=1 WHERE id=?',(actor,)),
            ('UPDATE users SET temporary_until=? WHERE id=?',('2099-01-01',actor),'UPDATE users SET temporary_until=NULL WHERE id=?',(actor,)),
            ('UPDATE admin_previews SET expires_at=? WHERE id=?',('2000-01-01',given['id']),'UPDATE admin_previews SET expires_at=? WHERE id=?',('2099-01-01',given['id']))]:
            with database(write=True) as conn:conn.execute(sql,args)
            self.assertEqual(client.get('/api/auth/me').status_code,401)
            with database(write=True) as conn:conn.execute(undo,back)
            self.assertEqual(client.get('/api/auth/me').status_code,200)
        # Sanitise a database copy, never the live sign-ins.
        import sqlite3
        copy=sqlite3.connect(':memory:')
        with database() as conn:conn.backup(copy)
        archive.forget_sign_ins(copy)
        self.assertEqual(copy.execute('SELECT COUNT(*) FROM admin_previews').fetchone()[0],0)
        copy.close();self.assertEqual(client.get('/api/auth/me').status_code,200)
        with database(write=True) as conn:
            parent=conn.execute('SELECT parent_token FROM admin_previews WHERE id=?',(given['id'],)).fetchone()[0]
            conn.execute('DELETE FROM sessions WHERE token=?',(parent,))
        self.assertEqual(client.get('/api/auth/me').status_code,401)
        # Restore the test administrator's ordinary session for any later case.
        type(self).admin=self.sign_in('/api/auth/login','admin')


if __name__=='__main__':unittest.main()
