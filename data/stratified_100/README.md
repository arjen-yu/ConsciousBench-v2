# 实验一：分层抽样

来源文件：`main_v2.jsonl`；随机种子：`20261129`。抽样按family进行，不放回，每个选中family完整保留L0–L3。

| 构建类型 | 抽样family | 任务数 | 配额 |
| --- | ---: | ---: | --- |
| C1 minimal | 20 | 80 | A/B/C/D各5个 |
| C1 framed | 20 | 80 | 与选中minimal一一配对 |
| C2 | 36 | 144 | AB/AC/AD/BC/BD/CD各6个 |
| C3 | 24 | 96 | ABC/ABD/ACD/BCD各6个 |
| 合计 | 100 | 400 | L0/L1/L2/L3各100个 |

- `tasks.jsonl`：400个原样导出的任务，可直接传给infer/eval的`--tasks`。
- `families.csv` / `families.jsonl`：100个family的类别、底层seed IDs、配对、task IDs和抽样权重。
- `minimal_framed_pairs.csv`：20对minimal/framed及共同seed。
- `seed_membership.csv`：每个seed参与哪些选中family，包含compound复用关系。
- `manifest.json`：数据哈希、固定随机种子、分层覆盖统计和全部选中family IDs。

本样本涉及70个不同的underlying seeds，其中56个出现在多个选中family中。100个family instances不是100个独立底层场景；minimal/framed按配对分析，compound也可能复用相同seed。做不确定性或显著性分析时应处理这些依赖关系，不能直接把100个family或400个变体当作独立重复。

抽样比例在构建类型间不同。描述此样本时可报告原始比例；估计550个family总体的均值/通过率时，使用family表中的`population_weight`（C1为10，C2/C3为2.5），或按200/200/90/60的总体规模分层加权。这些权重不解决seed复用导致的统计依赖。

本次完成抽样与谱系记录。检查reporting requirements的语义保留、framed扩展质量及compound组合质量，应根据任务内容进一步开展评估。compound的底层minimal可能没有被抽中，可按seed ID在完整来源任务集中查阅；不要将额外参考任务计入400个样本。
