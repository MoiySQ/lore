# LCE 研究到实现映射

LCE 将研究结论限制为可验证的教学约束，不把脑成像结果直接转换成固定的学习参数。

| 依据 | 引擎约束 |
| --- | --- |
| Understanding by Design | 先定义可观察成果，再规划验收证据和教学活动 |
| Evidence-Centered Design | 每项能力必须有证据、失败条件和验收目标 |
| 示范逐步撤除 | `Capability.demo`、`practice`、`evidence` 分离，状态从辅助到独立 |
| 检索练习 | `LessonPlan.review` 和 `Capability.recall` 记录主动回忆 |
| 间隔学习 | `LearnerProfile.retention_days` 为后续复习调度保留输入 |
| Exercism | 区分能力、术语、练习和前置依赖 |
| Oppia | 保留常见误解、证据和学习状态字段 |
| CurricularAnalytics | 传递约简、关键路径和依赖结构分析 |
| Pyperplan | 从验收目标反向计算必要能力闭包并裁剪无关内容 |

研究记录只说明采用了什么设计约束。它不声称这些参数已经证明了真实学员的学习效果。
