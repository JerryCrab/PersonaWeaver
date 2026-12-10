"""Safe model-visible authorization details: never interpolate chat text or credentials."""
from .memory_contract import WRITE_TOOLS

class WriteDenied(PermissionError):
    def __init__(self,tool,role,phase,reason):
        required=WRITE_TOOLS.get(tool,'main')
        role_required='extract' if tool in WRITE_TOOLS else 'main'
        self.detail=dict(code='memory_write_denied',tool=tool,actual_role=role,actual_phase=phase or 'none',required_role=role_required,required_phase=required,reason=reason)
        super().__init__('memory_write_denied: actual_role='+role+' actual_phase='+str(phase or 'none')+' required_role='+role_required+' required_phase='+required+' reason='+reason)


_RECOVERY = {
 'invalid_card_parameters':'Supply a configured deck ID/name/alias and a positive integer count.',
 'unknown_deck':'Use an ID/name/alias in the startup-loaded decks.json catalog; no fallback deck is selected.',
 'card_count_out_of_range':'Reduce count to the selected deck card count; draws have no replacement.',
 'card_operation_conflict':'Use a new operation ID for changed arguments; completed operations keep their original result.',
 'search_excludes_profile_and_id':'Search accepts only event/knowledge and cannot include id; use exact read for profile.',
 'invalid_search_query':'Supply a nonblank description of at most 2000 characters.',
 'invalid_search_limit':'Use an integer limit from 1 through 50.',
 'invalid_read_parameters':'Use browse(kind,offset), exact(kind,id), or search(query,kind,limit,offset).',
 'read_before_write_required':'Read the exact target ID, then retry with its returned revision.',
 'revision_conflict':'Reread the exact target; review concurrent changes before retrying.',
 'unsupported_action':'Event supports create only; knowledge supports create/revoke only.',
 'target_not_found':'Read or search for an existing target ID; do not invent an ID.',
 'target_already_revoked':'The entry is already revoked; do not revoke it again.',
 'unresolved_write_failure':'Correct each failed create candidate with corrects_failures=[its failure_id]; unrelated success or receipt retry cannot resolve it. Otherwise leave the stage failed/partial.',
 'invalid_correction_reference':'corrects_failures must reference unresolved failure IDs returned by this same job, stage and write tool. A failed correction resolves nothing; include all relevant failure IDs in the next corrected create.',
 'commit_operation_conflict':'Do not reuse an operation ID with different arguments.',
}

def public_error(error):
    code = error if error in _RECOVERY else 'invalid_memory_arguments'
    return code, _RECOVERY.get(code,'Check the tool schema, allowed fields, category/basis, event period and authorized identities; correct and retry.')
