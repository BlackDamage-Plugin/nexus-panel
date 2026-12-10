Set WshShell = CreateObject("WScript.Shell")
Dim rootDir, uiDir
rootDir = Left(WScript.ScriptFullName, InStrRev(WScript.ScriptFullName, "\") - 1)
uiDir = rootDir & "\Sadece Çeviri"
WshShell.CurrentDirectory = uiDir
WshShell.Run "pythonw ng_app.py", 0, False
