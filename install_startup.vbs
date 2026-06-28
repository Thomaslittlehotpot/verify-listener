' 验证码监听器 - 自启动快捷方式创建脚本
' 双击运行即可安装开机自启动

Dim objShell, objFSO, startupFolder, shortcutPath
Dim pythonwPath, scriptPath

Set objShell = CreateObject("WScript.Shell")
Set objFSO = CreateObject("Scripting.FileSystemObject")

pythonwPath = "C:\Users\Administrator\AppData\Local\Programs\Python\Python314\pythonw.exe"
scriptPath  = objFSO.GetParentFolderName(WScript.ScriptFullName) & "\verification_code_listener.py"

If Not objFSO.FileExists(pythonwPath) Then
    MsgBox "Error: pythonw.exe not found" & vbCrLf & pythonwPath, 48, "Install Failed"
    WScript.Quit 1
End If

If Not objFSO.FileExists(scriptPath) Then
    MsgBox "Error: script not found" & vbCrLf & scriptPath, 48, "Install Failed"
    WScript.Quit 1
End If

startupFolder = objShell.SpecialFolders("Startup")
shortcutPath = startupFolder & "\VerificationCodeListener.lnk"

If objFSO.FileExists(shortcutPath) Then
    objFSO.DeleteFile shortcutPath, True
End If

Dim shortcut
Set shortcut = objShell.CreateShortcut(shortcutPath)
shortcut.TargetPath = pythonwPath
shortcut.Arguments = """" & scriptPath & """"
shortcut.WorkingDirectory = objFSO.GetParentFolderName(scriptPath)
shortcut.Description = "Auto-copy verification codes to clipboard"
shortcut.WindowStyle = 7
shortcut.Save()

MsgBox "Startup shortcut installed!" & vbCrLf & vbCrLf & _
       "Location:" & vbCrLf & shortcutPath & vbCrLf & vbCrLf & _
       "After next reboot, the listener will auto-start in background.", 64, "Success"

Dim result
result = MsgBox("Start the listener now?", 36, "Start Now")
If result = 6 Then
    objShell.Run """" & pythonwPath & """ """ & scriptPath & """", 0, False
    MsgBox "Listener started in background!", 64, "Started"
End If
