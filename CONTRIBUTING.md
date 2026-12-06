# 贡献指南 (Contributing)

感谢关注 **千星奇域审核提示器 (Miliastra Review Watcher)**！为保证项目安全、稳定且适合开源分发，请在提交改动前确认以下规范：

## 1. 只读安全红线（不可妥协）

- `src/` 下**严禁**引入或调用任何向目标窗口发送键鼠输入、消息或抢占焦点的 API（包括但不限于 `SendInput`、`mouse_event`、`keybd_event`、`PostMessage`、`SendMessage`、`SetCursorPos`、`SetForegroundWindow`、`ShowWindow`、`pyautogui`、`pynput`、`keyboard`）。
- 必须通过 `tests/test_safety_readonly.py` 静态安全检查。

## 2. 开源隐私与代码卫生

- 请勿在源码、测试、文档或示例文案中提交个人账号信息（如 UID）、个人测试截图或本机绝对路径。
- 本地私有测试素材请统一放入 `.local/`（已被 `.gitignore` 忽略）。
- 必须通过 `tests/test_oss_hygiene.py` 隐私与卫生检查。

## 3. 本地运行测试

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
```
