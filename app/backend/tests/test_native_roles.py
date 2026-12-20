"""Source roles across lists and headings; invented wording, no downloaded pattern."""
import hashlib
import unittest

import native_fixtures as nf
from app.native import document,roles


class Roles(unittest.TestCase):
    def test_listed_definitions_and_explanations_stay_outside_work_without_hiding_commands(self):
        self.assertTrue(roles.reference('• Ch Chain','Stitch Abbreviations'))
        self.assertTrue(roles.reference('2. Rep Repeat','Stitch Abbreviations'))
        self.assertTrue(roles.reference('Using a larger hook is intentional. It helps reduce curling. For more information, read our crochet guide.','Supplies'))
        self.assertTrue(roles.reference('In the forward pass, the loops are collected on the hook. In the return pass, they are worked off.','Notes'))
        self.assertFalse(roles.reference('• Ch 12, then insert the hook.','Stitch Abbreviations'))
        self.assertFalse(roles.reference('Using the larger hook, join yarn and work to the end.','Supplies'))
        self.assertFalse(roles.reference('Using wool that is soft, join the next piece.','Supplies'))
        self.assertFalse(roles.reference('Using a larger hook is helpful; work until 12 cm long.','Supplies'))
        self.assertFalse(roles.reference('For more information, read the guide and then work until it fits.','Supplies'))
        self.assertFalse(roles.reference('With yarn held double, work until the piece fits.','Notes'))
        self.assertFalse(roles.reference('When the piece is long enough work the next section.','Notes'))
        self.assertFalse(roles.reference('In the next round work to the marker.','Notes'))
        self.assertFalse(roles.reference('### Repeat row 1 until the piece fits.','Notes'))
        self.assertFalse(roles.reference('• Ch Chain','Instructions'))
        self.assertEqual(roles.classify('• Yarn: smooth wool for practising.','body',None)['type'],'meta')

    def test_marked_command_heading_needs_review_while_marked_rows_keep_their_arithmetic(self):
        text='## Stitch Abbreviations\n\n• Ch Chain\n\n• Rep Repeat\n\n## Supplies\n\nUsing a larger hook is intentional. It helps reduce curling.\n\n• Cast on 4 sts.\n\n## Row 1: k4 (4 sts).\n\n### Bind Off\n\nBind off 4 sts.'
        source=nf.manifest_of(text);info=nf.info_of(source)
        review=document.empty_review('knitting','en','unknown',profile=roles.PROFILE)
        before=document.derive(source,info,review)
        items=[n for s in before['sections'] for n in s['items']]
        row=next(n for n in items if n['type']=='row');self.assertEqual(row['computed'],[4])
        heading=next(n for n in items if n.get('text')=='### Bind Off')
        self.assertTrue(heading['heading_candidate']);self.assertEqual(heading['status'],'unresolved')
        for i,node in enumerate(n for n in items if n['type']=='prose' and n.get('text')!='Bind off 4 sts.'):
            review['classifications'].append({'id':f'role-{i}','target':node['id'],
                'target_sha256':hashlib.sha256(node['text'].encode()).hexdigest(),
                'as':'heading' if node==heading else 'reference','reason':None,'note':'Checked against the source structure and words.'})
        work=next(n for n in items if n.get('text')=='Bind off 4 sts.')
        review['classifications'].append({'id':'bind-work','target':work['id'],'target_sha256':document._sha(work['text']),
            'as':'work','reason':None,'note':'Follow the exact bind-off instruction; its count is not calculated.'})
        after=document.derive(source,info,review);document.validate(after,source,info)
        self.assertEqual(after['source'],before['source'])
        self.assertIn('Bind Off',[s['title'] for s in after['sections']])
        self.assertEqual(sum(n['type']=='reference' for s in after['sections'] for n in s['items']),3)
        self.assertEqual(next(n for s in after['sections'] for n in s['items'] if n['type']=='row')['computed'],[4])
        self.assertFalse(roles.heading_candidate('### Row 3: k4.'))
        self.assertFalse(roles.heading_candidate('### Ch 12, then turn.'))
        self.assertFalse(roles.heading_candidate('## Stitch Abbreviations'))
        self.assertFalse(roles.heading_candidate('### Row 2 Forward Pass:'))
        self.assertFalse(roles.heading_candidate('Bind Off'))
        self.assertEqual(roles.classify('### Row 2 Forward Pass:','body',None),{'type':'heading','title':'Row 2 Forward Pass:'})
        self.assertEqual(roles.classify('### Row 2 Return Pass:','body',None),{'type':'heading','title':'Row 2 Return Pass:'})
        self.assertFalse(roles.reference('### Bind Off','Notes'))
        from app.native import transfer
        self.assertTrue(after['summary']['approvable'],after['diagnostics'])
        portable=transfer.from_approved(after,{})
        transfer.validate(portable);self.assertEqual(portable['sections'],after['sections'])
        self.assertNotIn('Checked against the source structure',str(portable))

    def test_tool_and_json_offer_the_same_source_roles_and_refuse_working_words_as_notes(self):
        import json
        from app.ai_import import native_tools,proposals,role_plan
        regions=[{'page':1,'id':'r1','text':'## Stitch Abbreviations\n\n• Ch Chain\n\n• Rep Repeat\n\n## Supplies\n\nUsing a larger hook is intentional. It helps reduce curling.\n\n## Row 1 Forward Pass:\n\nInsert the hook and draw up a loop.\n\n### Bind Off','kind':'body'}]
        regions[0]['text'] += '\n\n7. rd:\n3\u2605 (= 3 sts)\n\n8-10. sr:\n3\u2605'
        manifest=nf.manifest_of(regions[0]['text'])
        regions=[{'page':p['number'],**r} for p in manifest['pages'] for r in p['regions']]
        units=proposals.units(regions,craft='crochet',profile=roles.PROFILE)
        base={'system':'unused','input':{'schema':'stitch-import-request/1','parser_profile':roles.PROFILE,
            'settings':{'craft':'crochet','language':'en','terminology':'us'},'scope':{'text_only':True},'regions':regions,'units':units}}
        payload=native_tools.prepare(base,version=6);native_tools.tool(payload)
        values={}
        for u in units:
            flags=payload['input']['library']['placement_options'][u['target']]
            if 'Ch Chain' in u['text'] or 'Rep Repeat' in u['text'] or u['text'].startswith('Using'):
                self.assertTrue(flags['reference'],repr(u));self.assertFalse(flags['as_written']);operation='reference'
            elif u['text']=='### Bind Off':self.assertTrue(flags['heading']);operation='heading'
            elif u['text'].startswith(('7. rd:', '8-10. sr:')):
                self.assertFalse(flags['reference']);operation='reference'  # a model's wrong role must stay unchanged
            elif u['text'].startswith('Insert'):self.assertFalse(flags['reference']);self.assertTrue(flags['as_written']);operation='as_written'
            else:values[u['target']]=None;continue
            values[u['target']]={'operation':operation,'source_quote':None,'chains':None,'text':None,'field':None,'explanation':'Check this role against the exact source.','uncertainty':None}
        raw={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'type':'function','function':{'name':'plan_native_import','arguments':json.dumps({'format':'stitch-native-plan/6','entries':values})}}]}}]}
        proposal=native_tools.proposal(raw,payload);proposals.for_payload(proposal,payload)
        self.assertEqual(sum(e['action']=='keep_reference' for e in proposal['entries']),3)
        self.assertEqual(sum(e['action']=='keep_work' for e in proposal['entries']),1)
        self.assertEqual(sum(e['action']=='keep_heading' for e in proposal['entries']),1)
        self.assertEqual(sum(e['action']=='keep' for e in proposal['entries']),2)
        json_payload=role_plan.prepare_json(base);proposals.for_payload(proposal,json_payload)
        blocked=next(e for e in proposal['entries'] if e['text'].startswith('7. rd:'))
        forged={**proposal,'entries':[{**e,'action':'keep_reference'} if e is blocked else e for e in proposal['entries']]}
        for request in (payload,json_payload):
            with self.assertRaises(ValueError):proposals.for_payload(forged,request)
        self.assertEqual(proposals.schema_for_payload(json_payload)['properties']['version']['enum'],[5])


if __name__=='__main__':unittest.main()
