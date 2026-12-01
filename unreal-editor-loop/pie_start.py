"""Start Play In Editor, loading a map first when it is given and not open.
Run in the editor: py "<absolute path>/pie_start.py" [/Game/Map]
Logs PIE_START: begin, one result line (play requested | already playing | map ...), then PIE_START: done."""
import sys
import unreal

unreal.log("PIE_START: begin")
level = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
current = world.get_outermost().get_name() if world else ""
target = sys.argv[1].split(".")[0] if len(sys.argv) > 1 else current
if level.is_in_play_in_editor():
    if target == current:
        unreal.log("PIE_START: already playing " + current)
    else:
        unreal.log_warning("PIE_START: map not loaded, Play is on in " + current)
elif target != current and unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages():
    # a script load does not ask to save: it would drop the unsaved level changes
    unreal.log_warning("PIE_START: map not loaded, unsaved changes in " + current)
elif target != current and not level.load_level(target):
    unreal.log_warning("PIE_START: map load failed " + target)
else:
    level.editor_request_begin_play()
    unreal.log("PIE_START: play requested " + target)
unreal.log("PIE_START: done")
