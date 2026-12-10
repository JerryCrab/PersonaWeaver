"""Current installed defaults are independent of saved history and frozen owners."""
import tempfile
import unittest
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.prompts import DEFAULTS
from DeepSeekRP.personaweaver.storage import Conflict

class DefaultRestoreTests(unittest.TestCase):
 def test_defaults_history_cas_and_bindings(self):
  with tempfile.TemporaryDirectory() as root:
   app=Application(root)
   try:
    # Synthetic older installation: revision 1 is deliberately not today's default.
    with app.db.transaction() as c:c.execute("UPDATE prompt_versions SET text='旧安装默认' WHERE name='reminder' AND revision=1")
    app.prompts.save('reminder','自定义提醒',1)
    epoch=app.prompts.freeze('epoch:synthetic');job=app.prompts.freeze('job:synthetic')
    before=app.prompts.get()
    self.assertEqual({x['name']:x['default_text'] for x in before['items']},DEFAULTS)
    for _ in range(2):self.assertEqual(app.prompts.get(),before)
    app.prompts.save('reminder',DEFAULTS['reminder'],2)
    item=next(x for x in app.prompts.get()['items'] if x['name']=='reminder')
    self.assertEqual(item['revision'],3);self.assertEqual(item['text'],DEFAULTS['reminder'])
    with self.assertRaises(Conflict):app.prompts.save('reminder','过期覆盖',2)
    self.assertEqual(app.prompts.current('reminder'),DEFAULTS['reminder'])
    self.assertEqual(app.prompts.freeze('epoch:synthetic'),epoch);self.assertEqual(app.prompts.freeze('job:synthetic'),job)
    with app.db.transaction(read_only=True) as c:
     self.assertEqual(c.execute("SELECT text FROM prompt_versions WHERE name='reminder' ORDER BY revision").fetchall()[0][0],'旧安装默认')
     self.assertEqual(c.execute("SELECT count(*) FROM prompt_versions WHERE name!='reminder'").fetchone()[0],len(DEFAULTS)-1)
   finally:app.close()
