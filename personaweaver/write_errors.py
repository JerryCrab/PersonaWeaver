"""Safe model-visible authorization details: never interpolate chat text or credentials."""
from .memory_contract import WRITE_TOOLS

class WriteDenied(PermissionError):
    def __init__(self,tool,role,phase,reason):
        required=WRITE_TOOLS.get(tool,'main')
        role_required='extract' if tool in WRITE_TOOLS else 'main'
        self.detail=dict(code='memory_write_denied',tool=tool,actual_role=role,actual_phase=phase or 'none',required_role=role_required,required_phase=required,reason=reason)
        super().__init__('memory_write_denied: actual_role='+role+' actual_phase='+str(phase or 'none')+' required_role='+role_required+' required_phase='+required+' reason='+reason)
