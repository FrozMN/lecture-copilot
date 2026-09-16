# 课堂笔记生成 Prompt（参考模板）

> 本文件为 prompt 设计参考。实际使用时由 `generate_notes.py` 内置模板生成，
> 如需自定义，可修改 `scripts/generate_notes.py` 中的
> `build_summary_prompt()` 与 `build_final_prompt()` 函数。
## Map 阶段（分块提炼）

```
你是一名课堂笔记助手。以下是一节课转录文本的第 {i}/{total} 部分。

请提取这一部分的：
1. 核心概念与定义
2. 关键结论或公式
3. 举例与说明

要求：忠实原文，不编造；用简洁的中文条目输出。
```

## Reduce 阶段（合并成稿）

```
你是一名严谨的课堂笔记整理助手。

课程：{course}
日期：{date}

【转录要点】
{summaries}

【课件内容】
{slides}

请生成一份结构化课堂笔记，要求：
1. 以转录要点为主体，课件用于补充公式/定义/结构
2. 结构：一句话总结 → 核心概念 → 重点内容 → 公式推导 → 疑点待确认
3. 只输出 markdown 正文（含小节标题），不要 YAML 元数据头
4. 不要输出课程主标题（系统已自动添加）
5. 忠实原始内容，不确定处标注"（待确认）"
6. 中文输出
```

## 专业术语注入建议

在录音阶段使用 `--prompt` 注入课程术语表，可显著提升识别率：

```bash
python scripts/record_and_transcribe.py \
  --name "中子成像-第1讲" \
  --prompt "中子成像 编码孔 闪烁体 光电倍增管 吸收截面 MLEM 散裂中子源 飞行时间"
```

## 定制建议

| 需求 | 调整方式 |
|------|----------|
| 更详细的笔记 | 提高 `max_tokens`（generate_notes.py 中） |
| 更简洁 | 降低 `max_tokens`，或在 prompt 中加"每节不超过 3 条" |
| 英文笔记 | prompt 末尾"中文输出"改为"English output" |
| 注入个性化风格 | 修改 build_final_prompt 中的"结构建议"部分 |
| 数学公式更多 | 在 prompt 中强调"公式用 LaTeX，完整列出推导步骤" |
