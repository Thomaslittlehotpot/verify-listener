# Windows Verification Code Extractor

自动从 Windows 通知弹窗中提取验证码，复制到剪贴板。

## 功能

- 🔍 监听 Windows 10/11 右下角通知弹窗
- 📋 自动识别验证码（支持中文/英文格式）并复制到剪贴板
- 🔊 轻柔水滴提示音（正弦波合成，非系统蜂鸣器）
- 🖱️ 鼠标 30 秒不动 → 自动降频检测
- 🎮 全屏应用（游戏/视频）→ 自动暂停检测

## 支持格式

- `验证码：123456`
- `验证码为772567`
- `验证码870864`
- `verification code: 123456`
- `code: 888888`

## 使用

```bash
# 安装依赖
pip install winrt-Windows.UI.Notifications
pip install winrt-Windows.UI.Notifications.Management
pip install winrt-Windows.Foundation.Collections
pip install pyperclip

# 运行
python verification_code_listener.py
```

或双击 `start_listener.bat` 启动。

## 开机自启

双击 `install_startup.vbs` 即可安装到开始菜单启动文件夹。

## 依赖

- Python 3.10+
- Windows 10 Build 14393+
- winrt 系列包
- pyperclip

## 工作原理

通过 Windows Runtime API (`UserNotificationListener`) 轮询通知列表，正则匹配验证码后复制到剪贴板。鼠标和全屏检测使用 ctypes 调用 Win32 API，零额外依赖。
