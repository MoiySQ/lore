# 用模型探索界面

当用户能完成一项操作，却需要反复尝试或绕路时，可以让模型根据页面状态逐步操作浏览器，记录它遇到的障碍。发布前请运行[桌面自动化回归](../../../README.md#自动化回归)。这里的探索测试独立运行，使用专用测试服务，不能代替桌面回归或真实供应商验证。

## 运行一个目标

先按[工程指南](../../../README.md#准备开发环境)安装依赖。以下 PowerShell 命令在 `Lore-app/lore-desktop/frontend` 执行。首次使用时复制[环境变量示例](.env.example)，填写支持 Chat Completions 的接口地址、密钥和模型 ID。

```powershell
npx.cmd playwright install chromium
if (-not (Test-Path tests/explorer/.env)) {
    Copy-Item tests/explorer/.env.example tests/explorer/.env
}
```

被测应用使用固定回复，**操作浏览器的模型会真实调用外部接口并可能计费**。页面快照与操作记录可能发给该服务。仅使用测试资料，勿在被测界面输入真实密钥。环境变量优先于 `.env`。

```powershell
$env:EXPLORER_GOAL = 'tests/explorer/goals/g5-canonical-misconception.md'
npm.cmd run explore
Remove-Item Env:EXPLORER_GOAL
```

[Playwright 配置](../../explorer.config.ts) 启动 8290 端口的后端和 3810 端口的前端，每轮重建测试工作区。一次只跑一个[目标](goals/)。若目标描述的按钮已经变化，先对照当前界面更新目标，再判断产品是否存在缺陷。

## 读懂结果

在 `tests/explorer/runs/<目标 ID>/<时间戳>/` 打开 `report.md`。`canonical` 表示沿预期路径完成，`detour` 表示通过其他路径完成，`blocked` 表示受阻。对照 `walls.jsonl`、`steps.jsonl` 和逐步截图，区分界面问题、环境错误和模型误操作。判定规则见[探索策略](policy.md)。

新增目标时，填写 `id`、`title`、`start_url`、`max_steps` 和 `max_walls`，写清可观察的完成条件。浏览器原生下拉框、新标签页和视觉对比度需要额外复核。稳定复现的问题应转成[桌面测试](../desktop/)中的确定性断言。
