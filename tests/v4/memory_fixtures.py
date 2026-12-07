"""Repository-level deletion fixtures use the same model retirement value; no admin endpoint."""
from types import SimpleNamespace
from DeepSeekRP.personaweaver.jobs import Jobs

def delete_fixture(memory,scope,kind,target,revision,operation):
    with memory.db.transaction() as c:
        value=Jobs._deleted(SimpleNamespace(app=SimpleNamespace(memory=memory)),c,scope,kind,target)
        return memory.apply(scope,kind,target,revision,value,operation,_connection=c,_retire_existing=kind=='event')
