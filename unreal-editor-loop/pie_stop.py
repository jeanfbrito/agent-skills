"""Stop Play In Editor. Run in the editor: py "<absolute path>/pie_stop.py"
Logs PIE_STOP: begin, one result line (stop requested | not playing), then PIE_STOP: done."""
import unreal

unreal.log("PIE_STOP: begin")
level = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
if level.is_in_play_in_editor():
    level.editor_request_end_play()
    unreal.log("PIE_STOP: stop requested")
else:
    unreal.log("PIE_STOP: not playing")
unreal.log("PIE_STOP: done")
