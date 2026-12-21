"""Written-pattern drafts (ADR-030, ST-101B), run by test_native.py in a fresh process with disposable storage.
Invented patterns and accounts only."""
import hashlib
import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest import mock

import native_fixtures as nf
from app.backups import restore, service as backups
from app.core.database import database
from app.core.paths import DB_PATH
from app.extraction import service as extraction
from app.native import grammar, service
from app.projects import revisions
from fastapi.testclient import TestClient
from app.main import app
from project_scenarios import PASSWORD, Household, new_id

UNTOUCHED = ("recipes", "pattern_originals", "project_sessions", "project_counters", "project_counter_events", "recipe_text_versions")


class Native(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guest = TestClient(app)

    def runTest(self):
        pass

    def setUp(self):
        service._paused.clear()
        service.wake()

    # ── helpers ──
    def text_pattern(self, text=nf.KNIT, client=None):
        title = f"Invented {new_id()[:6]}"
        waiting = self.ok((client or self.ana).post("/api/import/text", json={"text": text, "title": title, "format": "markdown"}))
        return self.ok((client or self.ana).post(f"/api/import/confirm/{waiting['recipe_id']}", json={"title": title}))["recipe_id"]

    def extracted(self, text=nf.KNIT, client=None, profile=None):
        """A pattern, its saved version and a finished extraction of its text."""
        client = client or self.ana
        recipe = self.text_pattern(text, client)
        self.ok(client.post(f"/api/recipes/{recipe}/revisions"))
        revision = self.ok(client.get(f"/api/recipes/{recipe}/extraction-sources"))["revisions"][0]
        asset = next(item for item in revision["files"] if item["kind"] == "text")
        made = self.ok(client.post(f"/api/recipes/{recipe}/extractions", json={"operation_id": new_id(), "revision_id": revision["id"], "asset_id": asset["asset_id"],
                                     **({'profile': profile} if profile is not None else {})}))
        for _ in range(400):
            seen = self.ok(client.get(f"/api/extractions/{made['id']}"))
            if seen["status"] not in ("queued", "running"):
                break
            time.sleep(0.025)
        self.assertEqual(seen["status"], "complete")
        return recipe, revision["id"], seen["id"]

    def create(self, recipe, extraction_id, op=None, client=None, craft="knitting", terminology="unknown", profile=None):
        return (client or self.ana).post(f"/api/recipes/{recipe}/native-drafts", json={"operation_id": op or new_id(), "extraction_id": extraction_id,
                                                                                       "craft": craft, "language": "en", "terminology": terminology,
                                                                                       **({'profile': profile} if profile is not None else {})})

    def wait(self, draft_id, client=None):
        for _ in range(400):
            seen = self.ok((client or self.ana).get(f"/api/native-drafts/{draft_id}"))
            if seen["status"] not in ("queued", "running"):
                return seen
            time.sleep(0.025)
        self.fail(f"still {seen['status']}")

    def drafted(self, text=nf.KNIT, client=None, extraction_profile=None, **more):
        recipe, revision, extraction_id = self.extracted(text, client, profile=extraction_profile)
        return recipe, revision, extraction_id, self.wait(self.ok(self.create(recipe, extraction_id, client=client, **more))["id"], client)

    def document(self, draft_id, client=None):
        return self.ok((client or self.ana).get(f"/api/native-drafts/{draft_id}/document"))

    def save(self, draft, review, op=None, client=None,organize=False):
        return (client or self.ana).post(f"/api/native-drafts/{draft['id']}/save", json={"operation_id": op or new_id(), "base_version": draft["version"],
                                                                                          "base_sha256": draft["document_sha256"], "review": review,**({'organize':organize} if organize else {})})

    def approve(self, draft, op=None, client=None, **more):
        return (client or self.ana).post(f"/api/native-drafts/{draft['id']}/approve", json={
            "operation_id": op or new_id(), "version": draft["version"], "document_sha256": draft["document_sha256"], "source_revision_id": draft["revision_id"],
            "manifest_sha256": draft["manifest_sha256"], "source_reviewed": True, **more})

    def figure_draft(self,profile='community-en/10'):
        from test_native_figures import diagram_pdf
        recipe=self.pattern(('assembly.pdf',diagram_pdf(),'application/pdf'),title='Invented assembly schematic')
        revision=self.ok(self.ana.get(f'/api/recipes/{recipe}/extraction-sources'))['revisions'][0]
        asset=next(a for a in revision['files'] if a['kind']=='pdf')
        extraction_id=self.ok(self.ana.post(f'/api/recipes/{recipe}/extractions',json={'operation_id':new_id(),
            'revision_id':revision['id'],'asset_id':asset['asset_id']}))['id']
        for _ in range(400):
            if self.ok(self.ana.get(f'/api/extractions/{extraction_id}'))['status']=='complete':break
            time.sleep(.025)
        draft=self.wait(self.ok(self.create(recipe,extraction_id,profile=profile))['id'])
        self.assertEqual(draft['status'],'open',draft)
        original=self.document(draft['id']);review=original['document']['review']
        review['figures'].append({'id':'join-diagram','page':1,'crop':[.2,160/300,.6,.8],'caption':'How the pieces meet',
            'file_sha256':draft['file_sha256'],'note':'My private schematic check.'})
        review['pages'].append({'id':'graphics-checked','page':1,'decision':'graphics_schematic','note':'These are reference schematics, not stitch charts.'})
        saved=self.ok(self.save(draft,review))
        self.assertEqual(saved['blocking'],0,self.document(draft['id'])['document']['diagnostics'])
        return recipe,revision['id'],extraction_id,saved

    def legend_draft(self,fragments=False,sequence=False,work=False):
        from reportlab.pdfgen import canvas
        pdf=io.BytesIO();page=canvas.Canvas(pdf,invariant=1);page.setFont('Helvetica',12)
        for y,text in ((750,'rd round'),(728,'X single crochet'),(706,'V 2 stitches into 1 stitch')):page.drawString(60,y,text)
        if work:
            page.drawString(60,684,'+ decrease (Skip a stitch,')
            page.drawString(60,662,'pull the yarn through both loops.)')
        page.showPage();page.setFont('Helvetica',12)
        lines=['Ch 8.','1. rd: (3X, V) 2 times (= 10 sts)','2. rd: 10X (= 10 sts)',
               '3. rd: in every stitch of the round before 2X (= 20 sts)']
        if fragments:lines.append('Row 4: sc 2, 1X, 2X, sc 15 (20 sts)')
        if sequence:lines+=['4. - 6. rd: 20X (= 20 sts)','7. sr: 20X, turn','8. rd*: 20X']
        if work:lines+=['4. rd: 4X \u00b7 (continue into the stitches below) 2X (= 10 sts)',
                         '5. rd: 3X \u00b7 (continue into the stitches above) 3X (= 6 sts)',
                         '6. rd: 2X \u00b7 + \u00b7 2X (= 5 sts)','7. rd: 3X \u00b7 + \u00b7 3X (= 7 sts)']
        for i,text in enumerate(lines):page.drawString(60,750-i*22,text)
        page.showPage();page.save()
        recipe=self.pattern(('legend.pdf',pdf.getvalue(),'application/pdf'),client=self.ana)
        source=self.ok(self.ana.get(f'/api/recipes/{recipe}/extraction-sources'))['revisions'][0]
        asset=next(a for a in source['files'] if a['kind']=='pdf')
        extraction_id=self.ok(self.ana.post(f'/api/recipes/{recipe}/extractions',json={'operation_id':new_id(),
            'revision_id':source['id'],'asset_id':asset['asset_id']}))['id']
        for _ in range(400):
            if self.ok(self.ana.get('/api/extractions/'+extraction_id))['status']=='complete':break
            time.sleep(.025)
        else:self.fail('Invented source extraction did not finish')
        draft=self.wait(self.ok(self.create(recipe,extraction_id,craft='crochet',terminology='us',profile='community-en/12'))['id'])
        return recipe,extraction_id,draft

    def source_preview(self,draft,client=None,**changes):
        return (client or self.ana).post(f"/api/native-drafts/{draft['id']}/source-readings",json={
            'base_version':draft['version'],'base_sha256':draft['document_sha256'],'pages':[2],
            'image_views':[{'page':1,'crop':[.05,.05,.65,.25]}],**changes})

    def test_source_legend_readings_need_no_ai_or_live_extraction_and_save_only_chosen_work(self):
        from app.core import features
        self.assertFalse(features.ai_enabled())
        _recipe,extraction_id,draft=self.legend_draft(sequence=True)
        self.ok(self.ana.post('/api/extractions/'+extraction_id+'/delete',json={'operation_id':new_id()}))
        before=self.document(draft['id'])
        preview=self.ok(self.source_preview(draft))
        self.assertEqual(preview['document_sha256'],before['document_sha256'])
        self.assertEqual(len(preview['readings']),4)
        self.assertEqual(self.document(draft['id'])['document_sha256'],before['document_sha256'])
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_attempts').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_connections').fetchone()[0],0)
        review=before['document']['review'];review['corrections']+=[item['correction'] for item in preview['readings']]
        operation=new_id();saved=self.ok(self.save(draft,review,operation))
        repeated=self.ok(self.save(draft,review,operation))
        self.assertEqual((saved['saved_version'],repeated['saved_version']),(2,2))
        after=self.document(draft['id']);self.assertEqual(after['document']['source'],before['document']['source'])
        self.assertIsNone(after['draft']['approved_revision_id'])
        rows=[node for section in after['document']['sections'] for node in section['items'] if node['type']=='row']
        self.assertEqual([node['computed'] for node in rows],[[10],[10],[20],[20]])
        self.assertEqual((rows[-1]['from'],rows[-1]['to']),(4,6))
        unresolved=[node['text'] for section in after['document']['sections'] for node in section['items']
                    if node['type']=='prose' and node['status']=='unresolved']
        self.assertTrue(any('7. sr:' in text for text in unresolved))
        self.assertTrue(any('8. rd*:' in text for text in unresolved))
        self.refused(self.source_preview(draft),409,'stale_draft')

    def test_source_readings_preserve_manual_wording_and_merge_two_distinct_fragments(self):
        from app.ai_import import proposals
        _recipe,_extraction,draft=self.legend_draft(fragments=True)
        before=self.document(draft['id']);review=before['document']['review']
        units=proposals.units(before['document']['source']['regions'],craft='crochet',profile='community-en/12')
        whole=next(u for u in units if u['text'].startswith('2. rd:'))
        part=next(u['fragment'] for u in units if 'fragment' in u and u['fragment']['statement_text'].startswith('Row 4:'))
        mine={'id':'my-row-two','target':whole['target'],'target_sha256':whole['target_sha256'],
              'text':'Round 2: sc in each st (10 sts)','reason':'Keep my own wording for this round.'}
        review['corrections']=[mine,{'id':'my-row-start','target':part['statement_target'],'target_sha256':part['statement_sha256'],
            'text':part['statement_text'].replace('sc 2','sc in next 2 sts',1),'reason':'My checked first two stitches.'}]
        saved=self.ok(self.save(draft,review));base=self.document(draft['id'])
        preview=self.ok(self.source_preview(saved))
        self.assertEqual(preview['edited_kept'],1)
        merged=next(r for r in preview['readings'] if r['correction']['target']==part['statement_target'])
        self.assertIn('sc in next 2 sts',merged['text']);self.assertNotIn('X',merged['text'])
        self.assertIn('My checked first two stitches.',merged['correction']['reason'])
        selected={r['correction']['target']:r['correction'] for r in preview['readings']}
        review=base['document']['review'];review['corrections']=[c for c in review['corrections'] if c['target'] not in selected]+list(selected.values())
        self.ok(self.save(saved,review));after=self.document(draft['id'])
        self.assertIn(mine,after['document']['review']['corrections'])
        self.assertEqual(after['document']['source'],before['document']['source'])
        rows=[n for s in after['document']['sections'] for n in s['items'] if n['type']=='row']
        self.assertEqual([n['computed'] for n in rows],[[10],[10],[20],[20]])

    def test_source_only_conditional_work_is_explicit_and_only_selected_bindings_are_saved(self):
        _recipe,_extraction,draft=self.legend_draft(work=True)
        original=self.document(draft['id']);review=original['document']['review']
        review['figures'].append({'id':'legend-reference','page':1,'crop':[.05,.05,.65,.25],'caption':'Legend reference',
            'file_sha256':draft['file_sha256'],'note':'Keep my source reference.'})
        draft=self.ok(self.save(draft,review));before=self.document(draft['id'])
        old=self.ok(self.source_preview(draft));self.assertEqual(len(old['readings']),3)
        self.refused(self.source_preview(draft,include_work=1),400,'invalid_request')
        preview=self.ok(self.source_preview(draft,include_work=True));self.assertEqual(len(preview['readings']),7)
        self.assertEqual(self.document(draft['id']),before,'preview is read-only')
        work=[r for r in preview['readings'] if r.get('unchecked')];self.assertEqual(len(work),4)
        selected=next(r for r in work if r['text'].startswith('Round 4:'))
        self.assertEqual(selected['text'],'Round 4: 4 sc, (continue into the stitches below) 2 sc (10 sts)')
        self.assertTrue(selected['classifications']);self.assertTrue(all(c['as']=='work' and c['id'].startswith('source-work-') for c in selected['classifications']))
        special=next(r for r in work if r['text'].startswith('Round 6:'))
        self.assertEqual(special['text'],'Round 6: 2 sc, decrease (Skip a stitch, pull the yarn through both loops.), 2 sc (5 sts)')
        structured=next(r for r in preview['readings'] if r['text'].startswith('Round 2:'))
        review=before['document']['review'];review['corrections']+=[selected['correction'],structured['correction'],special['correction']]
        review['classifications']+=selected['classifications']+special['classifications']
        op=new_id();self.ok(self.save(draft,review,op));self.ok(self.save(draft,review,op))
        after=self.document(draft['id']);self.assertEqual(after['document']['source'],before['document']['source'])
        self.assertEqual(after['document']['figures'],before['document']['figures']);self.assertIsNone(after['draft']['approved_revision_id'])
        rows=[n for s in after['document']['sections'] for n in s['items'] if n['type']=='row']
        self.assertEqual([(n['from'],n['computed']) for n in rows],[(2,[10]),(4,[None]),(6,[None])])
        self.assertTrue(any(n['type']=='work' and 'below' in n['text'] for n in rows[1]['clauses']))
        self.assertTrue(any(n['type']=='work' and 'pull the yarn through both loops' in n['text'] for n in rows[-1]['clauses']))
        self.assertTrue(any(n['type']=='prose' and '5. rd:' in n['text'] for s in after['document']['sections'] for n in s['items']))
        self.assertTrue(any(n['type']=='prose' and '7. rd:' in n['text'] for s in after['document']['sections'] for n in s['items']))
        with database() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_attempts').fetchone()[0],0)
        cards_review=json.loads(json.dumps(after['document']['review']));cards_review['profile']='source-cards/1'
        self.ok(self.save(after['draft'],cards_review,organize=True));organized=self.document(draft['id'])['document']
        self.assertEqual(organized['source'],after['document']['source']);self.assertEqual(organized['figures'],after['document']['figures'])
        self.assertEqual(organized['sections'],after['document']['sections'],'editing step layout keeps existing chosen work and its diagram')

    def test_source_preview_checks_owner_current_version_and_membership_after_reading(self):
        from app.native import source_routes
        from fastapi.responses import Response
        _recipe,_extraction,draft=self.legend_draft()
        for client in (self.ben,self.admin):
            self.refused(self.source_preview(draft,client),404,'native_draft_not_found')
        self.assertIn(self.source_preview(draft,self.guest).status_code,(401,403))
        self.refused(self.source_preview(draft,image_views=[{'page':1,'crop':[.5,.2,.2,.6]}]),400,'source_readings_choices')
        self.refused(self.source_preview(draft,pages=[500]),400,'source_readings_choices')
        original=source_routes.extraction._child;folders=[]
        def changed(request,*args,**kwargs):
            answer=original(request,*args,**kwargs)
            if request['mode']=='native_source_readings':
                self.assertIsNotNone(answer[1],answer[0])
                folders.append(answer[1])
                review=self.document(draft['id'])['document']['review'];review['settings']['terminology']='unknown'
                self.ok(self.save(draft,review))
            return answer
        with mock.patch.object(source_routes.extraction,'_child',changed):
            self.refused(self.source_preview(draft),409,'stale_draft')
        self.assertEqual(len(folders),1)
        self.assertTrue(all(not folder.exists() for folder in folders if folder))
        def disabled(*args,**kwargs):
            with database(write=True) as conn:conn.execute("UPDATE users SET disabled_at='2026-12-20' WHERE id=?",(self.ana_user['id'],))
            return Response(b'invented picture',media_type='image/png')
        try:
            with mock.patch('app.charts.service._picture',side_effect=disabled):
                response=self.ana.get(f"/api/native-drafts/{draft['id']}/figures/pages/1/picture")
            self.assertEqual(response.status_code,403,response.text)
        finally:
            with database(write=True) as conn:conn.execute('UPDATE users SET disabled_at=NULL WHERE id=?',(self.ana_user['id'],))

    def test_source_schematic_is_cropped_checked_and_kept_inside_the_native_revision(self):
        from app.native import figures
        recipe,revision,extraction_id,draft=self.figure_draft()
        path=f"/api/native-drafts/{draft['id']}/figures/pages/1/picture"
        preview=self.ana.get(path);self.assertEqual(preview.status_code,200,preview.text[:200] if preview.status_code!=200 else '')
        self.assertEqual(preview.headers['cache-control'],'private, no-store')
        for client in (self.ben,self.admin):self.refused(client.get(path),404,'native_draft_not_found')
        self.assertIn(self.guest.get(path).status_code,(401,403))
        before=self.document(draft['id']);png=figures.checked_png(before['document']['figures'][0]['image'])
        self.assertLess(len(png),100000)
        review=before['document']['review'];review['figures'][0]['caption']='The same diagram, with a clearer caption'
        changed=self.ok(self.save(draft,review));after=self.document(draft['id'])
        self.assertEqual(after['document']['figures'][0]['image'],before['document']['figures'][0]['image'])
        approved=self.ok(self.approve(changed))['revision']
        project=self.project(recipe,revision_id=approved['id'])
        native=self.ok(self.ana.get(f"/api/projects/{project['id']}/native"))
        self.assertEqual(figures.checked_png(native['figures'][0]['image']),png)
        self.assertEqual([n['type'] for s in native['sections'] for n in s['items']],['setup','row'])
        removed=__import__('copy').deepcopy(review);removed['figures']=[]
        # The decision cannot hide graphics when its stored image has been removed.
        fresh=self.wait(self.ok(self.create(recipe,extraction_id,profile='community-en/10'))['id'])
        gone=self.ok(self.save(fresh,removed))
        self.assertIn('graphics_not_interpreted',[d['code'] for d in self.document(gone['id'])['document']['diagnostics']])

    def resolved(self, draft):
        """The review that resolves what the KNIT pattern leaves open: the XL count, and its finishing kept as prose."""
        doc = self.document(draft["id"])["document"]
        items = [item for section in doc["sections"] for item in section["items"]]
        row7 = next(item for item in items if item["type"] == "row" and item["from"] == 7)
        _kind, region, start = row7["id"].split(":")
        text = next(r for r in doc["source"]["regions"] if r["id"] == region)
        a, b = next((a, b) for a, b in grammar.statements(text["text"], text["kind"]) if a == int(start))
        prose = next(item for item in items if item["type"] == "prose")
        review = doc["review"]
        review["corrections"] = [{"id": "c1", "target": f"{region}:{a}", "target_sha256": hashlib.sha256(text["text"][a:b].encode()).hexdigest(),
                                  "text": "Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 101, 109) sts).", "reason": "XL by arithmetic"}]
        review["classifications"] = [{"id": "k1", "target": prose["id"], "target_sha256": hashlib.sha256(prose["text"].encode()).hexdigest(),
                                      "as": "prose", "reason": None, "note": "finishing kept as written"}]
        return review

    def member(self, prefix):
        name = f"{prefix}{new_id()[:6]}"
        self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}))
        return self.sign_in("/api/auth/login", name), self.rows("SELECT id FROM users WHERE username=?", name)[0][0]

    def snapshot(self):
        with closing(sqlite3.connect(DB_PATH)) as conn:
            return {table: conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in UNTOUCHED}

    def gone_everywhere(self, draft_id, client=None, code="native_draft_not_found"):
        for path in ("", "/document", "/versions", "/download", "/pages/1/picture"):
            self.refused((client or self.ana).get(f"/api/native-drafts/{draft_id}{path}"), 404, code)

    # ── the owner's draft, from source to approval ──
    def test_source_cards_keep_source_through_replay_approval_pins_and_export(self):
        from app.native import document,transfer
        text='Sizes: S (L)\n\nYarn: 2 (3) skeins.\n\nFold the two pieces together.\nSew around the edges.'
        recipe,revision,_extraction,draft=self.drafted(text,profile='community-en/12')
        old=self.ok(self.ana.post('/api/projects',json={'recipe_id':recipe,'revision_id':revision,'creation_key':new_id()}))
        initial=self.document(draft['id']);notes=initial['document']['review']
        notes['pages']=[{'id':'my-page-note','page':1,'decision':'order_reviewed','note':'My private source-order check.'}]
        draft=self.ok(self.save(draft,notes));before=self.document(draft['id']);review=json.loads(json.dumps(before['document']['review']))
        review['profile']='source-cards/1'
        self.refused(self.save(draft,review),400,'invalid_review')
        self.refused(self.save(draft,review,organize=1),400,'invalid_request')
        organize_op=new_id();draft=self.ok(self.save(draft,review,organize_op,organize=True))
        repeated=self.ok(self.save(before['draft'],review,organize_op,organize=True));self.assertEqual(repeated['saved_version'],draft['saved_version'])
        self.assertEqual(draft['profile'],'source-cards/1')
        self.assertEqual(self.document(draft['id'])['document']['sections'],before['document']['sections'])
        historical=self.ok(self.ana.get(f"/api/native-drafts/{draft['id']}/document",params={'version':before['version']}))
        self.assertEqual(historical['document'],before['document'])
        region=next(r for r in before['document']['source']['regions'] if r['text'].startswith('Fold'))
        review['classifications']=[{'id':'source-card','target':f"prose:{region['id']}:0",'target_sha256':region['sha256'],
            'as':'work','reason':None,'note':'My private seam review.','span':[0,region['length']],'label':'Finish the seam'}]
        operation=new_id();saved=self.ok(self.save(draft,review,operation))
        self.assertEqual(self.ok(self.save(draft,review,operation))['saved_version'],saved['saved_version'])
        after=self.document(draft['id']);self.assertEqual(after['document']['source'],before['document']['source'])
        self.assertEqual(after['document']['sizes'],before['document']['sizes'])
        self.assertIsNone(after['draft']['approved_revision_id']);self.assertEqual(saved['blocking'],0,after['document']['diagnostics'])
        invalid=json.loads(json.dumps(review));invalid['classifications'][0]['span'][1]+=1000
        self.refused(self.save(saved,invalid),400,'invalid_review');self.assertEqual(self.document(draft['id']),after)
        for person in (self.ben,self.admin):self.refused(self.save(saved,review,client=person),404,'native_draft_not_found')
        approved=self.ok(self.approve(saved))['revision']
        fetched=self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions/{approved['id']}/native"))
        passed=transfer.from_approved(fetched,{});transfer.validate(passed)
        self.assertNotIn('My private seam review.',json.dumps(passed));self.assertNotIn('My private source-order check.',json.dumps(passed))
        project=self.ok(self.ana.post('/api/projects',json={'recipe_id':recipe,'revision_id':approved['id'],'creation_key':new_id()}))
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{project['id']}/native")),fetched)
        self.refused(self.ana.get(f"/api/projects/{old['id']}/native"),404,'native_not_found')
        exported=self.ana.get(f"/api/projects/{project['id']}/export",params={'format':'zip'})
        self.assertEqual(exported.status_code,200)
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
            native=json.loads(archive.read('native/pattern.stitch-native.json'))
        self.assertEqual(native,fetched)

    def test_guided_details_resume_privately_and_apply_atomically_with_the_chosen_native_revision(self):
        recipe,revision,_,draft=self.drafted(nf.ROUNDS,craft='crochet')
        path=f"/api/native-drafts/{draft['id']}/guide"
        original=self.ok(self.ana.get(f'/api/recipes/{recipe}'))
        project=self.ok(self.ana.post('/api/projects',json={'recipe_id':recipe,'creation_key':new_id()}))
        guide=self.ok(self.ana.get(path));self.assertEqual((guide['version'],guide['stage']),(0,0))
        roles=self.ok(self.ana.get(path+'/roles'))
        self.assertEqual((roles['document_sha256'],roles['version']),(draft['document_sha256'],draft['version']))
        fields={key:guide[key] for key in ('version','stage','title','details','base')}
        fields.update(title='Weekend mittens',stage=1,details={**fields['details'],'designer':'A friendly maker','materials':'Soft wool','terminology':'uk'})
        for client in (self.ben,self.admin):
            self.refused(client.get(path),404,'native_draft_not_found')
            self.refused(client.get(path+'/roles'),404,'native_draft_not_found')
            self.refused(client.put(path,json=fields),404,'native_draft_not_found')
        self.assertIn(self.guest.get(path).status_code,(401,403))
        first=self.ok(self.ana.put(path,json=fields));self.assertEqual(first['version'],1)
        self.assertEqual(self.ok(self.ana.put(path,json=fields)),first)  # lost answer
        self.refused(self.ana.put(path,json={**fields,'stage':2}),409,'guide_changed')
        self.assertEqual(self.ok(self.ana.get(path))['details']['designer'],'A friendly maker')
        self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{recipe}'))['title'],original['title'])
        self.assertEqual(self.ok(self.ana.get(f"/api/native-drafts/{draft['id']}"))['version'],draft['version'])
        self.refused(self.approve(draft,guide_version=first['version']),409,'guide_changed')
        final=self.ok(self.ana.put(path,json={**fields,'version':first['version'],'stage':3}))
        op=new_id();approved=self.ok(self.approve(draft,op=op,guide_version=final['version']))
        self.assertEqual(self.ok(self.approve(draft,op=op,guide_version=final['version'])),approved)
        shown=self.ok(self.ana.get(f'/api/recipes/{recipe}'))
        self.assertEqual(shown['title'],'Weekend mittens');self.assertEqual(shown['details']['designer'],'A friendly maker')
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{project['id']}"))['revision_id'],project['revision_id'])
        from app.charts import passing
        with database() as conn:
            native=conn.execute('SELECT * FROM pattern_revision_native WHERE revision_id=?',(approved['revision']['id'],)).fetchone()
            self.assertTrue(passing.compatible(conn,recipe,approved['revision']['id'],native['source_revision_id']))
            self.assertEqual(conn.execute('SELECT title FROM pattern_revisions WHERE id=?',(revision,)).fetchone()[0],original['title'])
        self.assertEqual(sorted(row[0] for row in self.rows('SELECT sha256 FROM pattern_revision_assets WHERE revision_id=?',revision)),
                         sorted(row[0] for row in self.rows('SELECT sha256 FROM pattern_revision_assets WHERE revision_id=?',approved['revision']['id'])))
        # A saved guide never overwrites a newer edit to the pattern itself.
        another,_,_,other=self.drafted('A weekend gift for a friend.\n\n'+nf.ROUNDS,craft='crochet',profile='community-en/12');other_path=f"/api/native-drafts/{other['id']}/guide"
        doc=self.document(other['id'])['document'];note=next(node for section in doc['sections'] for node in section['items'] if node['type']=='prose')
        eligible=self.ok(self.ana.get(other_path+'/roles'))['references']
        self.assertIn(note['id'],eligible)
        self.assertTrue(all(node['id'] not in eligible for section in doc['sections'] for node in section['items'] if node['type'] in ('setup','row')))
        review=doc['review'];review['classifications'].append({'id':'background','target':note['id'],
            'target_sha256':hashlib.sha256(note['text'].encode()).hexdigest(),'as':'reference','reason':None,'note':'Keep this with the notes.'})
        other=self.ok(self.save(other,review));self.assertEqual(other['blocking'],0)
        seen=self.ok(self.ana.get(other_path));body={key:seen[key] for key in ('version','stage','title','details','base')};body['stage']=3
        saved=self.ok(self.ana.put(other_path,json=body))
        with database(write=True) as conn:conn.execute('UPDATE recipes SET title=? WHERE id=?',('Changed in another window',another))
        self.refused(self.approve(other,guide_version=saved['version']),409,'guide_pattern_changed')
        self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{another}'))['title'],'Changed in another window')

    def test_a_draft_is_reviewed_corrected_and_approved_into_a_new_revision(self):
        recipe, revision, extraction_id, draft = self.drafted()
        self.assertEqual((draft["status"], draft["version"], draft["blocking"]), ("open", 1, 2))
        project = self.ok(self.ana.post("/api/projects", json={"recipe_id": recipe}))   # started before: pinned to today's files
        before = self.snapshot()
        listed = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))
        current, old_fingerprints = listed["current_revision_id"], self.rows("SELECT id, fingerprint FROM pattern_revisions WHERE recipe_id=?", recipe)

        read = self.document(draft["id"])
        doc = read["document"]
        self.assertEqual((read["version"], doc["schema"], doc["summary"]["approvable"]), (1, "stitch-native", False))
        self.assertEqual([label["label"] for label in doc["sizes"]["labels"]], ["XS", "S", "M", "L", "XL", "2XL"])
        self.assertNotIn(recipe, json.dumps(doc))   # no private ids in the content
        self.refused(self.approve(draft), 409, "not_approvable")

        saved = self.ok(self.save(draft, self.resolved(draft)))
        self.assertEqual((saved["saved_version"], saved["version"], saved["blocking"], saved["advisory"]), (2, 2, 0, 1))
        versions = self.ok(self.ana.get(f"/api/native-drafts/{draft['id']}/versions"))["items"]
        self.assertEqual([(v["version"], v["origin"]) for v in versions], [(2, "edited"), (1, "parsed")])
        self.refused(self.approve(saved, source_reviewed=False), 400, "source_not_reviewed")
        approved = self.ok(self.approve(saved))
        new = approved["revision"]
        self.assertEqual((approved["draft"]["status"], new["source_number"]), ("approved", 1))

        after = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))
        self.assertEqual(after["current_revision_id"], current)   # today's files still match the same version
        shown = {item["id"]: item for item in after["revisions"]}
        self.assertEqual(shown[new["id"]]["native"]["source_number"], 1)
        self.assertIsNone(shown[revision]["native"])
        self.assertEqual(self.rows("SELECT id, fingerprint FROM pattern_revisions WHERE recipe_id=? AND id<>?", recipe, new["id"]), old_fingerprints)
        self.assertEqual(self.snapshot(), before)   # the project, the library and its files are as they were
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{project['id']}"))["revision_id"], project["revision_id"])
        self.assertEqual(sorted(r[0] for r in self.rows("SELECT sha256 FROM pattern_revision_assets WHERE revision_id=?", new["id"])),
                         sorted(r[0] for r in self.rows("SELECT sha256 FROM pattern_revision_assets WHERE revision_id=?", revision)))

        native = self.ana.get(f"/api/recipes/{recipe}/revisions/{new['id']}/native")
        self.assertEqual((native.status_code, native.headers["cache-control"]), (200, "private, no-store"))
        self.assertIn("filename*=UTF-8''", native.headers["content-disposition"])
        self.assertEqual(hashlib.sha256(native.content).hexdigest(), saved["document_sha256"])
        started = self.ok(self.ana.post("/api/projects", json={"recipe_id": recipe, "revision_id": new["id"]}))   # chosen explicitly
        self.assertEqual(self.ana.get(f"/api/projects/{started['id']}/native").content, native.content)
        self.refused(self.ana.get(f"/api/projects/{project['id']}/native"), 404, "native_not_found")
        fresh = self.ok(self.ana.post("/api/projects", json={"recipe_id": recipe}))   # without a choice: today's files, as always
        self.assertEqual(fresh["revision_id"], project["revision_id"])

        package = self.ana.get(f"/api/projects/{started['id']}/export", params={"format": "zip"})
        self.assertEqual(package.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
            self.assertEqual(archive.read("native/pattern.stitch-native.json"), native.content)
            listed = json.loads(archive.read("manifest.json"))
        self.assertEqual((listed["native"]["sha256"], listed["native"]["source_revision_number"]), (saved["document_sha256"], 1))
        self.assertIn("approved_written_pattern", listed["included"])
        plain = self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "json"}).json()
        self.assertNotIn("native", plain)   # an old project's export is as it was
        text = self.ana.get(f"/api/projects/{started['id']}/export", params={"format": "text"})
        self.assertNotIn(b"stitch-native", text.content)   # ordinary text never becomes the draft

        draft_file = self.ana.get(f"/api/native-drafts/{draft['id']}/download", params={"version": 1})
        self.assertEqual((draft_file.status_code, draft_file.headers["cache-control"]), (200, "private, no-store"))
        self.assertEqual(json.loads(draft_file.content)["summary"]["approvable"], False)

    def test_approving_an_older_source_never_takes_todays_files(self):
        recipe, revision, extraction_id, draft = self.drafted(nf.ROUNDS, craft="crochet")
        self.ok(self.ana.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": "Changed today."}))
        today = self.ok(self.ana.post(f"/api/recipes/{recipe}/revisions"))
        self.assertNotEqual(today["id"], revision)
        approved = self.ok(self.approve(draft))["revision"]
        self.assertEqual((approved["source_number"], approved["number"]), (1, today["number"] + 1))
        text = self.rows("SELECT sha256 FROM pattern_revision_assets WHERE revision_id=? AND role='text'", approved["id"])
        self.assertEqual(text, self.rows("SELECT sha256 FROM pattern_revision_assets WHERE revision_id=? AND role='text'", revision))
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))["current_revision_id"], today["id"])

    # ── replay, conflicts and two windows ──
    def test_repeats_answer_the_same_and_stale_or_reused_requests_are_refused(self):
        recipe, revision, extraction_id, draft = self.drafted()
        again = self.ok(self.create(recipe, extraction_id, op="create-op-1"))
        self.assertEqual(self.ok(self.create(recipe, extraction_id, op="create-op-1"))["id"], again["id"])
        self.refused(self.create(recipe, extraction_id, op="create-op-1", craft="crochet"), 409, "operation_reused")
        review = self.resolved(draft)
        first = self.ok(self.save(draft, review, op="save-op-1"))
        self.assertEqual(self.ok(self.save(draft, review, op="save-op-1"))["saved_version"], 2)   # a lost answer, asked again
        self.assertEqual(self.rows("SELECT COUNT(*) FROM native_draft_versions WHERE draft_id=?", draft["id"])[0][0], 2)
        stale = self.save(draft, review)   # another window, still at version 1
        detail = self.refused(stale, 409, "stale_draft")
        self.assertEqual(detail["current"]["version"], 2)
        self.refused(self.save(draft, {**review, "settings": {**review["settings"], "terminology": "us"}}, op="save-op-1"), 409, "operation_reused")
        self.refused(self.approve(draft), 409, "stale_draft")   # an approval prepared for version 1
        racing = []
        threads = [threading.Thread(target=lambda op=op: racing.append(self.approve(first, op=op))) for op in ("approve-a", "approve-b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        statuses = sorted(answer.status_code for answer in racing)
        self.assertEqual(statuses, [200, 409])
        won = next(answer.json() for answer in racing if answer.status_code == 200)
        lost = next(answer.json() for answer in racing if answer.status_code == 409)
        self.assertEqual(lost["detail"]["code"], "draft_approved")
        self.assertEqual(lost["detail"]["revision_id"], won["revision"]["id"])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revision_native n JOIN pattern_revisions r ON r.id=n.revision_id WHERE r.recipe_id=?", recipe)[0][0], 1)
        for op in ("approve-a", "approve-b"):   # each repeated: the one that won names its revision, the other is refused again
            answer = self.approve(first, op=op)
            self.assertIn(answer.status_code, (200, 409))
            if answer.status_code == 200:
                self.assertEqual(answer.json()["revision"]["id"], won["revision"]["id"])
        self.refused(self.save(first, review), 409, "draft_approved")
        # The same reviewed document of the same source, approved again from a new draft, is the same revision.
        twin = self.wait(self.ok(self.create(recipe, extraction_id))["id"])
        twin = self.ok(self.save(twin, review))
        self.assertEqual(twin["document_sha256"], first["document_sha256"])
        self.assertEqual(self.ok(self.approve(twin))["revision"]["id"], won["revision"]["id"])

    def test_a_delayed_answer_never_reaches_somebody_signed_out(self):
        fay, user = self.member("fay")
        recipe, revision, extraction_id, draft = self.drafted(client=fay)
        release, entered = threading.Event(), threading.Event()
        real = service._checked

        def slow(request):
            entered.set()
            release.wait(10)
            return real(request)
        answers = []
        with mock.patch.object(service, "_checked", slow):
            review = self.document(draft["id"], fay)["document"]["review"]
            thread = threading.Thread(target=lambda: answers.append(self.save(draft, review, client=fay)))
            thread.start()
            entered.wait(10)
            self.ok(self.admin.put(f"/api/admin/users/{user}", json={"active": False}))
            release.set()
            thread.join()
        self.assertIn(answers[0].status_code, (401, 403))   # turned off while it was checked: nothing is kept, nothing is told
        self.assertEqual(self.rows("SELECT version FROM native_drafts WHERE id=?", draft["id"])[0][0], 1)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM native_draft_versions WHERE draft_id=?", draft["id"])[0][0], 1)

    # ── the source may go; the draft and the approved content stay ──
    def test_drafts_and_approved_content_outlive_their_extraction(self):
        recipe, revision, extraction_id, draft = self.drafted(nf.ROUNDS, craft="crochet")
        manifest_sha = draft["manifest_sha256"]
        self.ok(self.ana.post(f"/api/extractions/{extraction_id}/delete", json={"operation_id": new_id()}))
        self.assertTrue(revisions.blob_path(manifest_sha).exists())   # kept by the draft, not by the extraction
        self.assertEqual(self.document(draft["id"])["version"], 1)
        approved = self.ok(self.approve(draft))["revision"]
        self.ok(self.ana.post(f"/api/native-drafts/{draft['id']}/delete", json={"operation_id": new_id()}))
        self.gone_everywhere(draft["id"])
        self.assertEqual(self.ana.get(f"/api/recipes/{recipe}/revisions/{approved['id']}/native").status_code, 200)
        native, kept = self.rows("SELECT native_sha256, manifest_sha256 FROM pattern_revision_native WHERE revision_id=?", approved["id"])[0]
        self.assertTrue(revisions.blob_path(native).exists() and revisions.blob_path(kept).exists())
        # Its extraction expiring does not end a draft either.
        recipe, revision, extraction_id, other = self.drafted(nf.ROUNDS, craft="crochet")
        with database(write=True) as conn:
            conn.execute("UPDATE extraction_jobs SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?", (extraction_id,))
        extraction.expire()
        self.assertEqual(self.ok(self.ana.get(f"/api/native-drafts/{other['id']}"))["status"], "open")
        self.ok(self.approve(other))

    def test_an_expired_draft_is_gone_before_and_after_clean_up_and_no_old_request_brings_it_back(self):
        recipe, revision, extraction_id, draft = self.drafted()
        review = self.resolved(draft)
        self.ok(self.save(draft, review, op="old-save"))
        hashes = [r[0] for r in self.rows("SELECT document_sha256 FROM native_draft_versions WHERE draft_id=?", draft["id"])]
        with database(write=True) as conn:
            conn.execute("UPDATE native_drafts SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?", (draft["id"],))
        self.gone_everywhere(draft["id"])
        self.refused(self.save(draft, review, op="old-save"), 410, "native_draft_gone")
        service.expire()
        self.gone_everywhere(draft["id"])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM native_drafts WHERE id=?", draft["id"])[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM native_requests WHERE draft_id=?", draft["id"])[0][0], 2)   # only ids and outcomes
        self.assertTrue(all(not revisions.blob_path(h).exists() for h in hashes))
        self.refused(self.save(draft, review, op="old-save"), 410, "native_draft_gone")
        self.refused(self.ana.post(f"/api/native-drafts/{draft['id']}/cancel", json={"operation_id": new_id()}), 404, "native_draft_not_found")

    # ── nobody else; and what goes with a pattern or an account ──
    def test_nobody_else_reaches_a_draft_or_approved_content(self):
        recipe, revision, extraction_id, draft = self.drafted(nf.ROUNDS, craft="crochet")
        review = self.document(draft["id"])["document"]["review"]
        approved = self.ok(self.approve(draft))["revision"]
        for client in (self.ben, self.admin):
            self.gone_everywhere(draft["id"], client)
            for path in ("/cancel", "/delete"):
                self.refused(client.post(f"/api/native-drafts/{draft['id']}{path}", json={"operation_id": new_id()}), 404, "native_draft_not_found")
            self.refused(self.save(draft, review, client=client), 404, "native_draft_not_found")
            self.refused(self.approve(draft, client=client), 404, "native_draft_not_found")
            self.refused(client.get(f"/api/recipes/{recipe}/revisions/{approved['id']}/native"), 404, "pattern_not_found")
            self.refused(client.get(f"/api/recipes/{recipe}/native-drafts"), 404, "pattern_not_found")
            self.refused(self.create(recipe, extraction_id, client=client), 404, "pattern_not_found")
        self.assertIn(self.guest.get(f"/api/native-drafts/{draft['id']}").status_code, (401, 403))

    def test_deleting_the_pattern_or_the_account_removes_drafts_and_keeps_pinned_content(self):
        eve, user = self.member("eve")
        recipe, revision, extraction_id, draft = self.drafted(nf.ROUNDS, client=eve, craft="crochet")
        approved = self.ok(self.approve(draft, client=eve))["revision"]
        pinned = self.ok(eve.post("/api/projects", json={"recipe_id": recipe, "revision_id": approved["id"]}))
        other = self.wait(self.ok(self.create(recipe, extraction_id, client=eve))["id"], eve)
        documents = [r[0] for r in self.rows("SELECT document_sha256 FROM native_draft_versions WHERE draft_id=?", other["id"])]
        self.assertEqual(eve.delete(f"/api/recipes/{recipe}").status_code, 409)   # a project uses it
        self.ok(eve.delete(f"/api/projects/{pinned['id']}"))
        native = self.rows("SELECT native_sha256 FROM pattern_revision_native WHERE revision_id=?", approved["id"])[0][0]
        self.ok(eve.delete(f"/api/recipes/{recipe}"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM native_drafts WHERE recipe_id=?", recipe)[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revision_native WHERE revision_id=?", approved["id"])[0][0], 0)
        self.assertFalse(revisions.blob_path(native).exists())
        self.assertTrue(all(not revisions.blob_path(h).exists() for h in documents if h != native))
        self.assertGreaterEqual(self.rows("SELECT COUNT(*) FROM native_requests WHERE user_id=?", user)[0][0], 2)
        self.ok(self.admin.put(f"/api/admin/users/{user}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{user}"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM native_requests WHERE user_id=?", user)[0][0], 0)

    # ── the worker: cancelling, late results, failures, restarts ──
    def test_cancelling_or_deleting_wins_over_a_late_result_and_the_next_draft_runs(self):
        recipe, revision, extraction_id = self.extracted(nf.ROUNDS)
        release, running = threading.Event(), threading.Event()
        real = service._publish

        def slow(*args):
            running.set()
            release.wait(10)
            return real(*args)
        with mock.patch.object(service, "_publish", slow):
            late = self.ok(self.create(recipe, extraction_id, craft="crochet"))
            running.wait(10)
            self.ok(self.ana.post(f"/api/native-drafts/{late['id']}/cancel", json={"operation_id": new_id()}))
            release.set()
            done = self.wait(late["id"])
        self.assertEqual((done["status"], done["version"]), ("cancelled", 0))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM native_draft_versions WHERE draft_id=?", late["id"])[0][0], 0)
        service._paused.set()
        waiting = self.ok(self.create(recipe, extraction_id, craft="crochet"))
        self.assertEqual(self.ok(self.ana.post(f"/api/native-drafts/{waiting['id']}/cancel", json={"operation_id": new_id()}))["status"], "cancelled")
        deleted = self.ok(self.create(recipe, extraction_id, craft="crochet"))
        self.ok(self.ana.post(f"/api/native-drafts/{deleted['id']}/delete", json={"operation_id": new_id()}))
        service._paused.clear()
        service.wake()
        self.gone_everywhere(deleted["id"])
        after = self.wait(self.ok(self.create(recipe, extraction_id, craft="crochet"))["id"])
        self.assertEqual(after["status"], "open")

    def test_a_failure_says_why_and_a_restart_never_starts_anything_by_itself(self):
        recipe, revision, extraction_id = self.extracted(nf.ROUNDS)
        with mock.patch.object(service, "PARSE_SECONDS", 0):
            failed = self.wait(self.ok(self.create(recipe, extraction_id, craft="crochet"))["id"])
        self.assertEqual((failed["status"], failed["failure_code"]), ("failed", "timeout"))
        service._paused.set()
        waiting = self.ok(self.create(recipe, extraction_id, craft="crochet"))
        service.recover()   # as at a start
        self.assertEqual(self.ok(self.ana.get(f"/api/native-drafts/{waiting['id']}"))["status"], "interrupted")
        service._paused.clear()
        service.wake()
        time.sleep(0.3)
        self.assertEqual(self.ok(self.ana.get(f"/api/native-drafts/{waiting['id']}"))["status"], "interrupted")
        self.refused(self.save(self.ok(self.ana.get(f"/api/native-drafts/{waiting['id']}")) | {"document_sha256": "0" * 64}, self.resolved_empty()),
                     409, "draft_not_open")

    def resolved_empty(self):
        return {"settings": {"craft": "crochet", "language": "en", "terminology": "us"}, "corrections": [], "classifications": [], "pages": []}

    def test_limits_hold(self):
        recipe, revision, extraction_id = self.extracted(nf.ROUNDS)
        service._paused.set()
        try:
            for _ in range(service.MOST_OPEN_EACH):
                self.ok(self.create(recipe, extraction_id, craft="crochet"))
            self.refused(self.create(recipe, extraction_id, craft="crochet"), 429, "native_busy")
        finally:
            service._paused.clear()
            service.wake()
        draft = self.wait(self.ok(self.ana.get(f"/api/recipes/{recipe}/native-drafts"))["items"][-1]["id"])
        big = self.resolved_empty() | {"classifications": [{"id": f"k{n}", "target": f"prose:p1r1:{n}", "target_sha256": "0" * 64, "as": "prose",
                                                            "reason": None, "note": "x"} for n in range(5001)]}
        self.refused(self.save(draft, big), 400, "invalid_review")
        page = self.ok(self.ana.get(f"/api/recipes/{recipe}/native-drafts"))
        self.assertLessEqual(len(page["items"]), service.MOST_LISTED)

    # ── backups ──
    def test_a_backup_keeps_drafts_and_approved_content_and_a_restored_copy_starts_nothing(self):
        _figure_recipe,_figure_revision,_figure_extraction,figure_draft=self.figure_draft()
        figure_approved=self.ok(self.approve(figure_draft))['revision']
        figure_bytes=self.ana.get(f"/api/recipes/{_figure_recipe}/revisions/{figure_approved['id']}/native").content
        recipe, revision, extraction_id, draft = self.drafted(nf.ROUNDS, craft="crochet")
        approved = self.ok(self.approve(draft))["revision"]
        kept = self.wait(self.ok(self.create(recipe, extraction_id, craft="crochet"))["id"])
        guide_path=f"/api/native-drafts/{kept['id']}/guide"
        guide=self.ok(self.ana.get(guide_path))
        self.ok(self.ana.put(guide_path,json={**{key:guide[key] for key in ('version','details','base')},'stage':1,'title':'Private weekend draft'}))
        expired = self.wait(self.ok(self.create(recipe, extraction_id, craft="crochet"))["id"])
        with database(write=True) as conn:
            conn.execute("UPDATE native_drafts SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?", (expired["id"],))
        service._paused.set()
        waiting = self.ok(self.create(recipe, extraction_id, craft="crochet"))
        run = backups._begin("manual", None)
        self.assertEqual(backups._run(run), "succeeded")
        native = self.rows("SELECT native_sha256 FROM pattern_revision_native WHERE revision_id=?", approved["id"])[0][0]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "restored"
            restore.restore(backups.FOLDER / run["file_name"], target)
            with closing(sqlite3.connect(target / "recipes.db")) as conn:
                states = dict(conn.execute("SELECT id, status FROM native_drafts WHERE recipe_id=?", (recipe,)).fetchall())
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM pattern_revision_native WHERE revision_id=?", (approved["id"],)).fetchone()[0], 1)
                self.assertEqual(conn.execute('SELECT title,stage FROM native_import_guides WHERE draft_id=?',(kept['id'],)).fetchone(),('Private weekend draft',1))
            self.assertEqual(states, {draft["id"]: "approved", kept["id"]: "open", waiting["id"]: "interrupted"})
            self.assertTrue((target / "revisions" / "blobs" / native[:2] / native).exists())
            for digest in (kept["document_sha256"], kept["manifest_sha256"]):
                self.assertTrue((target / "revisions" / "blobs" / digest[:2] / digest).exists())
            digest=hashlib.sha256(figure_bytes).hexdigest()
            self.assertEqual((target/'revisions'/'blobs'/digest[:2]/digest).read_bytes(),figure_bytes)
        self.ok(self.ana.post(f"/api/native-drafts/{waiting['id']}/cancel", json={"operation_id": new_id()}))
        service._paused.clear()

    def test_the_child_folders_do_not_stay(self):
        before = sorted(Path(tempfile.gettempdir()).glob("native-*"))
        recipe, revision, extraction_id, draft = self.drafted(nf.ROUNDS, craft="crochet")
        saved = self.ok(self.save(draft, self.document(draft["id"])["document"]["review"]))
        self.refused(self.save(draft, self.resolved_empty()), 409, "stale_draft")
        self.refused(self.save(saved, self.resolved_empty() | {"classifications": [{"id": "k1", "target": "prose:p1r1:0", "target_sha256": "0" * 64,
                                                                                     "as": "acknowledged", "reason": None, "note": "x"}]}), 400, "invalid_review")
        dangling = self.ok(self.save(saved, self.document(draft["id"])["document"]["review"] | {"corrections": [{
            "id": "c1", "target": "p1r9:0", "target_sha256": "0" * 64, "text": "Rnd 1: 6 sc in magic ring (6 sts).", "reason": "made on other text"}]}))
        self.assertEqual(dangling["blocking"], 1)   # a decision about text that is not there blocks; it is never applied
        self.refused(self.approve(dangling), 409, "not_approvable")
        self.assertEqual(sorted(Path(tempfile.gettempdir()).glob("native-*")), before)

if __name__ == "__main__":
    unittest.main()
