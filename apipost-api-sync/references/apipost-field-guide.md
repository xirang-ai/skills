# APIPost 工具与字段指南

本指南整理自 **2026-12-17 一次 APIPost MCP 会话实际暴露的工具定义和返回结果**，是 schema 快照而不是永久规格，也不是根据 APIPost 网页版或其他版本的想当然补全。使用前以当前会话实际的 `create_target` 完整 JSON Schema 判断“字段是否存在、是否必填”，以 `get_target_detail` 的实际返回确认字段形状。工具或 schema 变化时，先重新看当前 schema，再按事实更新此文件。

## 1. 当前 MCP 工具与能力边界

| 工具 | 用途 | 事实与注意 |
| --- | --- | --- |
| `get_project_tree` | 列团队、项目、分支 | 返回 IDs 与名称；名称可能重复，写作用 `project_id` |
| `search_target` | 按名称、URL、父节点、类型查节点 | 只返回节点摘要，需再用 `get_target_detail`；支持 `target_types` |
| `get_target_detail` | 读 API、目录、文档详情 | 写入前后都读；返回包含只读的内部 ID 和版本号 |
| `get_global_param_details` | 读项目全局参数 | 返回项目级 header/query/body/cookie 参数、认证与任务脚本；内容随项目配置而变，不能假定为空或 `noauth` |
| `get_env_details` | 读环境、服务 URL、环境变量 | 真实返回 `env_id`、`name`、`server_list`、`env_var_list` 等；环境变量可能是密钥 |
| `search_model` | 查数据模型 | 可选；模型为空不代表接口没有字段结构 |
| `create_target` | 新建 API、目录、文档 | 可填字段见下文；不能据此假定 APIPost 允许同名节点 |
| `delete_targets` | 按 `project_id` + `target_ids` 批量删除节点 | 不可逆；重建更新时只传确认过的旧节点 ID |
| `import_swagger` | 导入 Swagger 3.0 | 批量导入工具，不是单接口更新或校验工具 |

**当前工具集中没有 `update_target` / `update_api`。** 不要停工等待它出现，也不要声称已经原位更新。已有接口改动的默认流程是：**保存旧详情 → `create_target` 新节点 → `get_target_detail` 核验新节点 → `delete_targets` 旧节点 → 再读并检索复核**。没有删除重建之外的安全写路径时，不要把本地 JSON 当成交付完成。

本指南的“必填”分两种情况，不能混为一谈：

- **schema 必填**：MCP 会因为缺失而拒绝创建。
- **本 Skill 要求填**：MCP 不强制，但为了接口文档可调用、可维护，必须写完整。

## 2. API 节点的 `create_target` 输入

### 2.1 顶层字段：schema、必填性与本 Skill 的要求

| 字段 | MCP schema 中的要求 | 本 Skill 怎么写 |
| --- | --- | --- |
| `project_id` | **必填** | 用 `get_project_tree` 返回的项目/分支 ID |
| `target_type` | **必填**，本任务取 `api` | 目录用 `folder`，文档用 `doc` |
| `name` | **必填**，字符串 | 写清动作 + 资源的最终名称；重建时没有改名工具，直接写最终名 |
| `method` | API **必填** | 真实 HTTP Method，大写 |
| `url` | API **必填**，最长 20480 | 写实际路径或完整 URL，保留 `{id}` 等路径参数；不要把 Query 拼进 URL 代替 `request.query` |
| `tool_version` | **必填**，常量 `"1.0.0"` | 按当前 schema 传 |
| `parent_id` | schema 未列入必填，属性说明“根目录传字符串 0” | **本 Skill 必须显式填写**：已有分组用其 `target_id`，根目录写 `"0"`；不要靠省略猜测位置 |
| `protocol` | 可选；枚举 `http/1.1`、`http/2.0`、`http/2`、`auto` | 按真实协议，默认仍应明确；不知道时不要乱选 |
| `description` | 可选，字符串 | **本 Skill 必填**：承载使用场景、步骤、限制和接口关系；MCP 没有另一个“场景”或“关联接口”字段 |
| `tags` | 可选，字符串数组 | 有依据时复用项目已有标签；不要为了关系而造标签 |
| `request` | 可选对象 | **本 Skill 必填**：见 2.3，认证/请求结构和示例都在这里 |
| `response` | 可选对象 | **本 Skill 必填**：见第 3 节，至少成功及代表性错误示例 |

`version`、`sort`、`target_id`、API 详情里的 `mark_id`、`param_id`、`example_id` 是读取结果里的标识/元数据，**不在 API 的 `create_target` 输入 schema 中**。从旧详情构造新节点输入时要剔除；不要指望 `sort` 能控制排序。`get_target_detail` 真实返回的顶层还含 `target_id`、`project_id`、`parent_id`、`target_type`、`name`、`version`、`sort`、`method`、`url`、`protocol`、`mark_id`、`description`、`request`、`response`、`tags`。

另两种节点在当前 schema 中可填的差异字段：

- `target_type: "folder"`：`description`、`request`、`server_id`（另有基础字段）。
- `target_type: "doc"`：`description`、`mark_id`、`tags`（另有 `project_id`、`parent_id`、`name`、`target_type`、`tool_version`）。
- API 分支没有 `mark_id` 输入声明；不要从 API 详情原样回传它。

### 2.2 `request.auth`：真实类型及每个类型的子对象

`request.auth.type` 默认 `inherit`，枚举还包括 `noauth`、`kv`、`bearer`、`basic`、`digest`、`hawk`、`awsv4`、`ntlm`、`edgegrid`、`oauth1`、`jwt`、`asap`、`oauth2`。类型选定后才填对应子对象；不确定授权流程时复用已核实的现有认证或标“待确认”，不要猜。

| `type` | schema 可见的专用对象及键 |
| --- | --- |
| `inherit` / `noauth` | 不另填专用对象 |
| `bearer` | `bearer.key` |
| `basic` | `basic.username`、`basic.password` |
| `kv` | `kv.key`、`kv.value`、`kv.in` |
| `digest` | `digest.username`、`password`、`realm`、`qop`、`algorithm`、`nonce`、`nc`、`cnonce`、`opaque` |
| `hawk` | `hawk.authId`、`authKey`、`algorithm`、`user`、`nonce`、`timestamp`、`delegation`、`extraData`、`default` |
| `awsv4` | `awsv4.accessKey`、`secretKey`、`region`、`service`、`sessionToken` |
| `ntlm` | `ntlm.username`、`password`、`entity`、`workstation` |
| `edgegrid` | `edgegrid.accessToken`、`clientToken`、`clientSecret`、`baseURi`、`headersToSign`、`nonce`、`timestamp`（`baseURi` 的大小写按 schema 原文） |
| `oauth1` | `oauth1.consumerKey`、`consumerSecret`、`token`、`tokenSecret`、`signatureMethod`、`callback`、`verifier`、`realm`、`nonce`、`timestamp`、`version` |
| `jwt` | `jwt.privateKey`、`alg`、`kid`、`iss`、`sub`、`aud`、`exp`、`claims` |
| `asap` | `asap.privateKey`、`kid`、`iss`、`sub`、`aud`、`exp`、`alg`、`claims` |
| `oauth2` | `oauth2.accessTokenUrl`、`authUrl`、`refreshTokenUrl`、`access_token`、`clientId`、`clientSecret`、`client_authentication`（`header`/`body`）、`grant_type`、`redirect_uri`、`challengeAlgorithm`（`S256`/`plain`）、`code_verifier`、`scope`、`state`、`addTokenTo`（`queryParams`/`header`）、`headerPrefix`、`username`、`password`、`tokenRequestParams`、`authRequestParams`、`refreshRequestParams` |

`oauth2` 的三种请求参数是对象数组，单项字段为 `key`、`value`、`enabled`（布尔）、`send_as`（`request_url` / `request_body` / `request_header`）。`grant_type` 的 schema 枚举是 `authorization_code`、`authorization_code_with_pkce`、`implicit`、`password_credentials`、`client_credentials`。

认证里的密钥、密码、Token 不能写真实值；用已有环境变量引用（如 `{{token}}`）或明确占位符，普通测试密码也要明显是假值。`inherit` 必须先读全局、目录和父级，确认继承了哪种认证，不能把需要登录的接口写成 `noauth`。

### 2.3 请求位置：全部真实容器

| 位置 | `request` 下的字段 | schema 中能看到的子项 |
| --- | --- | --- |
| Header | `request.header.parameter` | 参数对象数组（见 2.4） |
| Query | `request.query.parameter`；`request.query.query_add_equal`（枚举 `1`/`-1`） | 参数对象数组；该枚举含义未在 schema 说明，沿用当前节点已有设置 |
| Cookie | `request.cookie.parameter`；`request.cookie.cookie_encode`（枚举 `1`/`-1`） | 参数对象数组；该枚举含义未在 schema 说明，沿用当前节点已有设置 |
| Path | `request.restful.parameter` | 参数对象数组；不是 Query |
| Body | `request.body` | 见 2.5 |
| 前置任务 | `request.pre_tasks` | 任务对象数组，见 2.6 |
| 后置任务 | `request.post_tasks` | 任务对象数组，见 2.6 |

### 2.4 参数对象：当前 `create_target` 可填的全部键

出现在 `header.parameter`、`query.parameter`、`cookie.parameter`、`restful.parameter`、`body.parameter`、`body.raw_parameter`、`response.example[].raw_parameter` 和 `response.example[].headers[]` 中。

| 键 | schema 事实 | 编写建议 |
| --- | --- | --- |
| `key` | 字符串，最长 1024 | 必写；字段名/点路径与示例一致，如 `data.user.id` |
| `value` | 字符串 | 必写示例值或 `{{变量}}`；即使字段类型是整数，这里也是字符串，业务里写 `"1"` 而不是数字 `1` |
| `description` | 字符串 | 必写含义、单位、枚举、默认值、可空性/条件必填；数组元素结构也写在这里 |
| `field_type` | 枚举：`array`、`boolean`、`number`、`integer`、`object`、`string`、`null`、`file`、`any`、`allOf`、`anyOf`、`oneOf` | 必写；按真实 DTO/Schema |
| `not_null` | 枚举数字 `1`（必填）/ `-1`（可选） | 必写，来自校验代码/Schema；条件必填放 `description` |
| `is_checked` | 枚举数字 `1`/`-1` | 1 表示参与文档/调试，-1 表示未启用；不要用 -1 偷偷藏掉需说明的内容 |
| `schema` | 任意 JSON Schema 值 | 能从代码/Schema 准确推导时填，如 `{"type":"integer","minimum":1}`；无把握不要编造 |
| `content_type` | 字符串 | 文件上传或该字段有特殊内容类型时填；不是乱填的 HTTP 总 Header |
| `file_name` | 字符串 | 仅文件上传字段使用 |
| `file_base64` | 字符串 | 仅确实要提供文件示例时使用；不要把真实敏感文件塞入文档 |
| `param_id` | 读取结果中有，**不在 create 参数对象 schema 中** | 只在旧详情里看到；构造新输入时剔除 |

`value` 是字符串、`raw` 是文本（`mode: json` 时其内容是合法 JSON），这两个层次不要混淆。参数顺序不是契约，`scripts/apipost_contract.py` 按 `key` 对齐。

### 2.5 `request.body`：全部真实模式与键

| 键 | schema 事实 | 怎么写 |
| --- | --- | --- |
| `mode` | 枚举 `none`、`form-data`、`urlencoded`、`binary`、`json`、`msgpack`、`xml`、`javascript`、`plain`、`html` | 按真实请求内容类型选，不要给 JSON API 乱加 form-data |
| `parameter` | 参数对象数组 | 请求字段的逐项定义、类型、说明、示例；嵌套字段也列 |
| `raw` | 字符串 | 可复制的示例文本；`mode=json` 时必须能解析为 JSON，并与 `parameter` 示例一致 |
| `raw_schema` | 任意 JSON Schema 值 | 能从代码/Schema 准确推导时填；没有依据就留空，不要编造 |
| `raw_parameter` | 参数对象数组 | schema 接受的结构化参数列表；常规字段表用 `parameter` 即可，不要两份互相冲突；旧节点已有值时按当前 schema 保留 |
| `binary` | 对象（schema 说明为 JSON 格式数据，默认 `{}`） | 仅在该项目已有用法/确需二进制配置时按当前 schema 保留或填写，不把普通文本塞进去 |

`none` 表示无 Body。上传文件可用 `form-data` 或 `binary` 并写明限制；不要把文件内容伪装成普通字符串样例。Query 参数放进 `request.query`，路径参数放进 `request.restful`，不要全丢进 JSON Body。

### 2.6 `pre_tasks` / `post_tasks`：真实可填但有条件使用

当前 schema 里两者都是任务对象数组，对象可有 `name`、`type`、`data`、`enabled`：

- `type` 枚举：`customScript`、`database`、`wait`、`assert`、`pickVars`。
- `data` 在 schema 中是任意 JSON 值（具体形状随任务类型）。
- `enabled` 枚举 `1`/`-1`。

它们属于 APIPost 调试/前后置脚本能力，不是使用说明的替代品，也不是文档完整度的必配项。只有接口已有真实可复用的脚本、取值或断言配置时才保留/补写；不要在文档同步任务里凭空编测试脚本。若旧接口已有这些配置，重建时确认 `get_target_detail` 返回了什么并原样保留可识别的配置，不要把“没返回”误认为一定不存在。

## 3. `response`：真实可填的全部结构

### 3.1 顶层

- `response.example`：响应场景数组。
- `response.is_check_result`：枚举 `1`/`-1`，schema 默认 `1`。它是 APIPost 配置项，不要把它当业务返回值；沿用项目现有设置。

### 3.2 每个 `response.example[]` 的键

| 键 | schema 事实 / 实际数据 | 编写要求 |
| --- | --- | --- |
| `raw` | 字符串 | **必写**该场景的响应示例；`expect.content_type` 含 json 或正文像 JSON 时必须合法 |
| `raw_parameter` | 参数对象数组（键集同 2.4） | **必写**逐字段说明；`key` 用与 `raw` 一致的点路径（例如 `data.token`、`data.user.id`）；只写 `raw` 会把字段说明留空 |
| `headers` | 参数对象数组 | 响应头是契约时填（如分页游标、限流信息），写含义、类型、值示例；普通`Content-Type` 至少由 `expect.content_type` 表达 |
| `expect.name` | 字符串 | 场景名，如“登录成功”“参数无效” |
| `expect.code` | 字符串，最长 128 | 场景状态码，可能是 HTTP 状态码或业务码；按项目约定填写，不擅自改写含义 |
| `expect.content_type` | 字符串 | 如 `application/json`；建议每条都明确 |
| `expect.is_default` | 枚举 `1`/`-1`，schema 默认 `1` | 1 标记默认主分支；通常只保留一个默认成功/主分支 |
| `expect.schema` | 任意 JSON Schema 值或布尔 | 有 schema 校验依据时填；不要猜 |
| `expect.verify_type` | 字符串 | 与现有 APIPost 校验习惯一致时填；不要杜撰 |
| `expect.mock` | 字符串 | 已知 mock 值/配置时才填，不是接口说明 |
| `expect.sleep` | 整数 | 只在项目已有延迟配置时沿用，schema 未给单位，不猜 |
| `example_id` | 读取结果中的内部标识，**不在 create 输入声明中** | 构造新节点时剔除；不能拿它当业务示例编号 |

至少一条成功示例和项目常见的错误示例。错误结构来自异常处理器或测试，不能照搬别的接口。响应例的默认标记、示例正文、内容类型、字段说明要互相一致。APIPost 的 `expect.code` 是字符串类型，写 `"0"` 不是数字 `0`。

## 4. 哪些字段真正承载“使用场景、说明、关系”

- **使用场景/用途/步骤/限制**：只能放在顶层 `description`。schema 没有单独的 scenario/usage 字段。
- **接口关系**：MCP 的 API 输入没有 relations 字段。写进 `description`，给出接口名 + Method + URL，必要时给 `target_id` 和数据流转说明；`tags` 只是字符串分类标签，不承担关系语义。
- **字段说明**：请求参数用各容器的 `parameter[].description`；响应用 `raw_parameter[].description`；统一响应壳的字段也写；不要把字段解释只留在 `raw` 的 JSON 里。
- **请求示例**：Query/Header/Cookie/Path 示例放各自参数对象的 `value`；JSON Body 示例放 `body.raw`，同时保留 `body.parameter`。响应示例放 `response.example[].raw`，并同时写 `raw_parameter`。
- **目录与层级**：只有 `parent_id`。想让接口换目录，也是新建到新 `parent_id` 后核验，再删旧节点；当前 MCP 没有 move 工具。
- **标签**：`tags` 是可选字符串数组。能复用已有标签就复用，不要为了凑字段创造关系标签。

## 5. 重建更新的输入与核验（没有原位更新工具时）

这是当前 MCP 的真实写路径。核心原则：**先写新，确认新，再删旧；任何一步证据不足都不删旧。**

### 5.1 从旧详情生成新输入

旧详情是 `get_target_detail` 的返回值（通常外层有 `code`/`msg`/`data`）。取 `data`，合入要修改的字段，然后去掉以下读取侧数据：

- 顶层 `target_id`、`version`、`sort`；API 详情里的 `mark_id`（API 输入分支未声明）。
- 所有参数对象的 `param_id`。
- 所有响应示例的 `example_id`。
- 不认识的读取侧字段和仅用于比较的字段；以当前 create schema 为准。

要保留的字段包括 `project_id`、`parent_id`、`target_type`、`name`、`method`、`url`、`protocol`、`description`、`tags`、`request`（含认证、五类参数容器、`pre_tasks`/`post_tasks`）和 `response`（含每个示例的 `raw`、`raw_parameter`、`headers`、`expect` 以及 `is_check_result`）。参数里的 `schema`、`query_add_equal`、`cookie_encode`、`raw_schema` 等也是可填输入的一部分，按旧详情/当前 schema 保留。

新节点使用最终 `name`、同样或按任务确定的 `parent_id`；`create_target` 若返回不含新 ID，就用 `search_target` 按目录、名称、Method、URL 找出新节点并排除旧 ID，然后立刻 `get_target_detail`。

### 5.2 必须先确认新节点，再删旧

1. 创建成功只算拿到一个候选，不算更新完成。读回新 `target_id` 的完整详情。
2. 比较旧详情和新详情：预期改动必须出现，非改动字段必须一致；`scripts/apipost_contract.py diff before.json after.json --recreated` 只忽略 `target_id` 变化，其他差异（包括 `parent_id`、auth、body、response、description、tags）仍会报告。
3. 运行 `audit after.json` 复核缺项，并人工式检查 JSON 示例、字段路径、必填性、默认分支、敏感值和关系。
4. 新节点不正确时：不要删旧节点。能确定只删本次创建的问题节点就删掉它；不能确定就报告“新旧两个 ID 同时存在，新节点未生效”。
5. 新节点正确后调用 `delete_targets`，传 `project_id` 和**旧节点**的 `target_ids`（数组），`tool_version: "1.0.0"`。不要批量删除父目录或其他接口。
6. 删除后再读新节点，并重新 `search_target` 同目录 API：新 ID 在、旧 ID 不在、同一 `method + URL` 只有一个活跃节点。旧 ID 删除失败时如实报告两个 ID，不要假装完成。

### 5.3 重建的代价和引用

重建会改变 `target_id`，并可能让旧节点的排序（`sort`）、历史版本、用例、评论或 MCP 未返回的附属数据丢失，不能承诺原样保留。旧详情里的 `version`、`sort` 等只读元数据不应假装能手写固定。用户已经接受用新建+删除替代缺失的更新能力时，按本流程执行；报告里仍要写清新旧 ID 和影响。

因为旧 `target_id` 失效：接口关系优先写名称 + Method + URL；若描述里写了 `target_id`，逐项核对是否指向仍存在的节点。其他接口如果引用了旧 ID，必须在同次任务中改成新 ID 或稳定的路由定位，否则明确列为未完成。不要把旧 ID 留在新描述里充当有效引用。

## 6. 事实边界、坑与自检

- schema 未声明“同目录名称唯一”。不要编造唯一性规则；实际写入时如果 `create_target` 因名称冲突拒绝，就停下并保留旧节点，如实报告。不要为了绕过冲突删旧后再建。
- 文件夹、API、文档的输入 schema 不完全相同；不要把文档的 `mark_id` 硬塞给 API，不要把 `server_id` 当 API 字段。
- `search_target` 摘要可用于定位；字段完整度、示例、认证、任务脚本只能看 `get_target_detail`。
- 同一个名称可能属于不同目录或不同 Method；用 `target_id` 记身份，用 `method + URL + parent_id` 判断定位是否重复。
- 父目录可能配置公共认证/Header/Query；`inherit` 不等于无认证，先读上下文再写 `noauth`。
- `raw` 是字符串而不是对象；`Body.mode=json` 时字符串内部必须是合法 JSON。`parameter[].value` 也是字符串。
- `response.raw_parameter` 未写时，APIPost 不会从 `raw` 自动生成你的字段说明；只给 `raw` 不算完整响应文档。
- `expect.is_default` 默认是 1，别忘了给错误示例设 `-1` 或按项目规范设置；默认分支多于一个时脚本只是警告，语义仍要检查。
- 不要在文档中暴露真实 Token、密码、密钥；使用 `{{变量}}` 或明显的假值。
- 工具写成功不等于完成：必须重新读新节点、确认旧节点消失、比较差异、审计缺项。脚本退出码 0 不能证明语义正确。
