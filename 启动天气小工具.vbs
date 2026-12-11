Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir
pyw = baseDir & "\.venv\Scripts\pythonw.exe"
entry = baseDir & "\weather_widget.py"
cmd = """" & pyw & """ """ & entry & """"
shell.Run cmd, 0, False
