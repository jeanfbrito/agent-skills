"""Run one console command where the Cmd box runs it: in the Play world during Play, else in the editor world.
Run in the editor: py "<absolute path>/console.py" <tag> <command words...>
Logs UE_CONSOLE: begin <tag> and UE_CONSOLE: done <tag> around the lines that the command writes."""
import sys
import unreal

# shortcut: UE splits py arguments at spaces and drops their quotes, so a quoted console argument loses its quotes;
# pass such a command through a .py file of its own
tag, command = sys.argv[1], " ".join(sys.argv[2:])
unreal.log("UE_CONSOLE: begin " + tag)
editor = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
unreal.SystemLibrary.execute_console_command(editor.get_game_world() or editor.get_editor_world(), command)
unreal.log("UE_CONSOLE: done " + tag)
