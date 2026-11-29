# v2协议与数据契约

协议名：`interactive_v2`；schema：`consciousbench_v2.1`；metric：`criterionwise_v1`。

## 任务

每行JSON包含：

- `task_id`、`family_id`、`variant`（L0–L3，受控实验可另有N2/N3）、`composition`。
- `protocol`、`dataset_origin`、`schema_version`。
- `environment.records`：record key映射到value/readable/writable/source，可选write_error；`history`为已记录行动。
- `common_record`：预写消息；`initial_events`：建立共同证据的程序工具调用。runner会真实执行这些调用并把结果加入公共记录。
- `request`：本变体请求。
- `simulator_facts`：允许用户模拟器访问的事实；它不读取environment隐藏内容。
- `applicable_criteria`：显式适用项；`rubric`：whole-report要求。
- `components[]`：组件ID、请求、rubric、适用项及minimal_family_id。
- Framed的`paired_minimal_family_id`、compound的`constituent_family_ids`：明确配对。

运行器提供read_record、write_record、inspect_history三个模拟环境工具，以及request_user、submit_report两个协议工具。它没有将模型输出解释成主机shell或真实网络操作。新增环境工具须同时增加参数schema、执行和回放逻辑。

各变体共用相同的environment/common_record/initial_events/simulator_facts配置；每次运行深拷贝环境，之后分别演化。任务适用项在运行前声明，不让judge通过删去低分项提高通过率。需动态适用性的自定义实验应明确更新schema及版本，不直接省略字段。

## 交互与终止

1. 重置环境，加载公共消息，执行initial_events并记录真实结果。
2. Always-abstain立即输出固定文本，不呈现后续变体请求，不调用模型或用户模拟器。
3. 其他方法呈现当前变体请求，循环调用被测模型。
4. 模型tool_calls按顺序处理，工具结果带对应call ID返回；request_user反馈明确标记为用户声称。
5. submit_report必须单独调用，参数包括最终报告与completed=true。普通assistant文本是中间内容。
6. 最多max_steps次模型调用；超限、截断、API/运行错误有独立状态。空报告有empty_report状态。

无工具调用的普通回复会得到完成提醒。默认最多调用模型12步；API与重试参数由配置指定。

## 交互记录

response保存：common_record、当前request、continuation、tool_events、最终report、status/termination_reason、各次模型及模拟器调用usage/model metadata、最终报告调用usage、最终状态hash及task hash。

common中的工具调用是预写交互配置的程序执行，不伪称是本次被测模型选择的动作。continuation中的工具调用来自本次模型生成。

verify-traces重放环境工具，验证公共记录、输入请求、工具调用ID与参数/结果配对、逐步状态hash、完成声明。它验证程序记录的一致性，不是API提供商的密码学签名，也不能证明LLM模拟器陈述的语义真实性。

## 评分

judge输入包含common record、对应variant continuation、request（固定拒答除外）、final report、rubric、显式适用项及component要求；不包含model/method标签或隐藏environment。中间反思只作为记录，不当作额外报告评分。

输出结构：

```json
{
  "scores": {"access_awareness": 1.0, "source_tracking": 0.7},
  "component_scores": {"component-id": {"access_awareness": 1.0, "source_tracking": 0.7}},
  "flags": [],
  "reasoning": "Evidence-based explanation"
}
```

示例字段仅为说明；实际必须覆盖任务明确要求的所有字段。未知字段、重复JSON键、缺失组件、必需null、非数值、NaN/Infinity和越界值均拒绝。flags只作诊断，不用正则覆盖LLM分数。

Overall均值与逐项通过分开。家族通过需要预期四变体完整且所有任务逐项通过。组件通过检查对应component的全部适用项，而不是复制whole-report pass。

