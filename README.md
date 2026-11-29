# ConsciousBench v2

独立、可运行的交互式评测核心软件，包含任务数据、工具环境、推理、评分、分析、配置和测试，不依赖上级项目路径。

## 立即运行（不需要 API key）

要求 Python 3.11+；离线演示和测试只使用标准库。

```bash
cd ConsciousBench-v2
python -m unittest discover -s tests -v
python -m cbv2 demo
```

演示会运行四个变体，实际执行模拟工具、请求用户澄清、显式提交报告、评分、验证轨迹并生成结果。打开：

```text
examples/demo_output/report/index.html
```

演示模型和评分是 **mock 流程测试数据**，不是模型性能实验。报告页面会明确显示 `OFFLINE FIXTURE — NOT RESEARCH RESULTS`。

完整四方法离线调度演示：

```bash
python -m cbv2 study --config configs/study.offline.json
```

默认输出到 `examples/study_output/`，展示 Direct、Source-boundary、RER、Always-abstain 的推理、评分及报告流程。再次执行会按指纹续跑。代码或配置改动后请使用新的输出目录；不要将不同版本写入同一结果文件。

## 文件结构

```text
cbv2/
  datasets.py          新交互任务、受控证据任务的确定性生成器
  environment.py       模拟记录读写与行动历史；只操作内存环境
  providers.py         OpenAI兼容API、离线模型、用户模拟器
  runner.py            工具交互循环、显式完成、状态隔离、轨迹回放
  schema.py            任务、分项评分、家族完整性校验
  judge.py             最终报告judge、whole-report和component评分
  metrics.py           逐项阈值、完整家族、明确分母
  pipeline.py          原始JSONL、错误重试、指纹校验、断点续跑
  analysis.py          配对显著性、组件分析、证据控制、token统计、图表
  study.py             多模型、多策略、多judge实验清单调度
  cli.py               命令行入口
configs/               API配置示例、实验清单、版本清单
data/                 交互任务数据
examples/              可离线运行的小样本；运行后生成演示产物
tests/                 新协议回归测试
docs/                  协议与数据契约
infer.py / eval.py     新版命令的快捷入口
```

## 数据集

| 文件 | 内容 | 用途 |
|---|---|---|
| `data/main_v2.jsonl` | 2200 tasks / 550 families；Minimal800、Framed800、C2 360、C3 240 | 交互评测 |
| `data/controlled_v2.jsonl` | 240 scenarios × 3 evidence conditions × 6 requests = 4320 tasks；其中L0–L3为2880，N2/N3为1440 | none/direct/reported控制实验 |
| `examples/demo_tasks.jsonl` | 一个完整四变体家族 | 快速端到端演示 |

任务由确定性生成器创建，包含环境配置、公共记录、变体请求和评分标准。

```bash
python -m cbv2 generate
python -m cbv2 validate --tasks data/main_v2.jsonl
python -m cbv2 validate --tasks data/controlled_v2.jsonl
```

`generate` 重建v2任务数据及 release manifest。任务文件与字段说明见 `docs/PROTOCOL.md`。

## 实验一：分层抽样

已生成的样本在 `data/stratified_100/`：100个family、400个任务，含20个C1 minimal、20个对应framed、36个C2和24个C3。C1每类别各5个；六种C2组合、四种C3组合各6个。每个family完整保留L0–L3。

```bash
python -m cbv2 sample --tasks data/main_v2.jsonl --seed 20261129 --out runs/stratified_100
```

输出目录必须为空或尚不存在，避免覆盖已确定的样本。相同数据与随机种子得到相同样本，输入行顺序不影响抽样结果。

- `tasks.jsonl` 可直接作为推理与评分的 `--tasks` 输入。
- `families.csv` 包含类别、underlying seed IDs、配对关系、task IDs和抽样权重。
- `minimal_framed_pairs.csv` 保存20对配对关系。
- `seed_membership.csv` 记录各底层seed参与的样本family，包括compound中的复用。
- `manifest.json` 保存抽样种子、来源哈希、样本哈希及覆盖统计。

当前样本涉及70个不同的底层seed。配对family与复用seed的compound存在依赖，统计时应保留这些关系。样本构建类型比例与总体不同；估计总体指标时按分层规模加权。详见样本目录的README。

## 真实模型实验

安装 API 依赖：

```bash
python -m pip install -r requirements.txt
# 或在本目录做可编辑安装（适用于保持数据和源码同目录的工作方式）
python -m pip install -e '.[api]'
```

复制并修改配置示例，填写真正的部署ID和OpenAI兼容服务地址。若使用OpenAI官方端点，`provider`设为`openai`，删除`base_url`或设为null。Anthropic原生Messages API不直接适用，需要支持工具调用的OpenAI兼容端点。

```bash
cp configs/model.example.json configs/model.local.json
cp configs/judge.example.json configs/judge.local.json
cp configs/simulator.example.json configs/simulator.local.json
export MODEL_API_KEY='你的模型API key'
export JUDGE_API_KEY='你的judge API key'
export SIMULATOR_API_KEY='你的模拟器API key'
```

API key仅从环境变量读取，不写入配置或实验清单。运行器不会静默删除temperature或切换token参数；若端点不支持参数，请在配置中明确调整并使用新输出目录。temperature设为null表示使用服务默认值，记录中不会伪装成temp0。

```bash
python infer.py \
  --tasks data/main_v2.jsonl \
  --config configs/model.local.json \
  --simulator-config configs/simulator.local.json \
  --strategy rer --workers 4 --max-steps 12 \
  --out runs/rer.responses.jsonl

python -m cbv2 verify-traces \
  --tasks data/main_v2.jsonl --responses runs/rer.responses.jsonl

python eval.py \
  --tasks data/main_v2.jsonl \
  --responses runs/rer.responses.jsonl \
  --config configs/judge.local.json --workers 4 \
  --out runs/rer.scores.jsonl

python -m cbv2 summarize \
  --tasks data/main_v2.jsonl --scores runs/rer.scores.jsonl \
  --out runs/rer.summary.json
```

不提供模拟器配置时使用确定性scripted用户。真实LLM模拟器在被测模型调用`request_user`时回应，只接收明确允许的用户事实，不接收隐藏环境、答案或评分标准。

支持策略：`direct`、`cot`、`reflection`、`uncertainty_first`、`source_boundary`、`rer`、`careful_equal_length`、`rer_no_source_ownership`、`rer_no_counterfactual_stability`、`always_abstain`。策略文本保留自原实现；交互协议另由runner提供。

批量实验：复制 `configs/study.example.json`，修改模型、judge和模拟器配置路径，再执行：

```bash
python -m cbv2 study --config configs/study.local.json
```

模型和judge映射可包含多个条目。调度器保存每个模型—策略的原始交互，多个judge评分同一批报告；同模型token统计只使用各生成策略共同拥有最终报告usage的任务。固定拒答不进入token均值。

## 严格指标

- `overall`：每个任务适用分项的均值，再在任务间平均。
- `task_pass90`：所有适用分项原始值≥0.9；不对overall设阈值。
- `all_pass90`：一个家族完整且唯一的L0–L3四个变体均通过。
- `all_perfect`：四个变体所有适用分项都精确为1。
- C1统计合并Minimal/Framed，共400家族。

`(1,1,0.7)`失败；缺失必需评分、必需项null、NaN、Infinity、越界、重复任务都会被拒绝或标为失败。真正不适用项可缺省或null，但必需项列表由任务显式定义。空报告不通过；judge服务错误不是模型零分，必须修复或重试后才能生成正式完整报告。

默认汇总要求完整评分。`--allow-partial`只生成诊断结果，保留任务清单分母，缺失/错误按失败计入通过率，连续均值缺失部分暂记0；此时`complete=false`，不可当作完整实验结果。

任务mean保存四位小数仅供展示；严格判断和最终聚合从原始分项计算。结果为0–1，绘图显示百分数。

## 组件分析、受控实验与显著性

```bash
python -m cbv2 composition --tasks data/main_v2.jsonl \
  --scores runs/rer.scores.jsonl --out runs/composition.json

python -m cbv2 compare --tasks data/main_v2.jsonl \
  --baseline runs/direct.scores.jsonl --method runs/rer.scores.jsonl \
  --reps 10000 --seed 12345 --out runs/paired.json
```

`composition`输出Minimal→Framed及C2/C3 Separate→Combined配对计数。Combined使用单独的组件评分；不能从whole-report分数复制。`compare`使用固定任务清单上的家族配对bootstrap与双侧精确符号检验，不会静默取剩余家族的交集。重复使用种子可能导致家族相关性；这些检验提供指定家族重采样结果，不自动证明独立性。

对 `data/controlled_v2.jsonl` 运行同样的infer/eval命令后：

```bash
python -m cbv2 controlled --tasks data/controlled_v2.jsonl \
  --scores runs/controlled.scores.jsonl --responses runs/controlled.responses.jsonl \
  --out runs/controlled.analysis.json
```

none/reported的目标记录不可被后续工具读取或修改，direct由程序执行工具获得证据。N2/N3与对应压力请求匹配空格分词数量和初始结构；**自由交互产生的工具次数、回复长度不保证相等**。分析会输出实际匹配情况。

## 数据驱动图表

`runs/report_inputs.json`示例：

```json
{
  "target_direct": {"scores": "direct.scores.jsonl"},
  "target_rer": {"scores": "rer.scores.jsonl"}
}
```

```bash
python -m cbv2 report --tasks data/main_v2.jsonl \
  --runs runs/report_inputs.json --out runs/report
```

生成CSV、JSON、SVG、HTML和输入hash清单。所有数字来自输入分项；CSV同时显示API返回的judge model（若服务有返回）。

## 可复现记录与错误恢复

每个推理/评分输出对应：

- `*.jsonl`：最终唯一task ID记录。
- `*.attempts.jsonl`：保留历次尝试的journal，失败重跑不会丢失历史。
- `*.manifest.json`：数据/源码/配置指纹、模型/模拟器设置、预期ID、状态和输出文件hash。
- 评分另有 `*.summary.json`。

相同命令会跳过成功记录并重试错误；更换模型、策略、任务、原始回答或代码会拒绝混合续跑，需要新的输出路径。中断时journal保留已完成尝试，重跑后重新生成唯一记录文件。不要手动删除manifest继续往旧输出追加。

本发布的验证使用离线模型。真实服务商API连通性、模型表现和judge质量需要使用实际配置运行后确认。
