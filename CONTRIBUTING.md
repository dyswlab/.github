# 贡献规范

适用于所有贡献者和自动化代理，实验室的仓库都用这一套。目标是 main 始终可发布，每次改动都经过审查、有据可查。

---

## 一、分支

- **main 只接受 Pull Request**，不能直接提交或推送。
- 分支一律从最新的 main 切出，按用途加前缀：

| 前缀 | 用途 |
|---|---|
| feat/ | 新功能 |
| fix/ | 修缺陷 |
| docs/ | 文档 |
| test/ | 测试 |
| refactor/ | 重构，不改行为 |
| perf/ | 性能 |
| chore/ | 依赖、构建、杂务 |
| ci/ | CI 与工具链 |
| hotfix/ | 线上紧急修复，仍然走 PR |

- 自动化代理的分支沿用它自己的前缀，比如 `claude/…`，其余规则相同。
- 共享分支不能 force-push；自己独占的分支 rebase 后用 `--force-with-lease`。

---

## 二、提交信息

采用 Conventional Commits 格式：

```text
<type>(<scope>)!: <中文描述>
```

- type 取 feat、fix、docs、test、refactor、perf、chore、ci、build、revert 之一。
- scope 可省略，填改动所在模块，用小写英文，多个用逗号分隔，比如 `ci`、`docs`。
- `!` 表示破坏性变更，同时在 footer 写 `BREAKING CHANGE: ...`。
- 描述用中文，说清改了什么，结尾不加句号，最好不超过 72 个字符。
- 正文写「为什么」，不复述 diff；footer 可以写 `Refs: #123`。
- **不能出现任何对话链接**：AI 对话、会话、项目线程、聊天分享链接一律不写，claude.ai、claude.com、chatgpt.com、gemini、kimi、豆包、deepseek 等都算；也不写 `Claude-Session:` 这类会话行，以及 `Generated with [Claude Code](…)` 这类带链接的署名。
- 署名可以保留，但只用纯文字，比如 `Co-Authored-By: 名字 <邮箱>` 或不带链接的 `Generated with Claude Code`。
- 要说明来源时，直接写结论，或者链接到仓库里的 issue、PR、文档。
- 这条规则由 `commit-msg` 钩子和 `pr-title` 检查自动拦截。禁止的链接清单在 [`.githooks/forbidden-links.regex`](.githooks/forbidden-links.regex)，遇到新的对话产品就往里加一行。

示例：

```text
fix(train): 数据集路径改成从配置读取

写死的盘符换一台电脑就找不到。
```

另外：

- 一个提交只做一件事，格式化和行为改动分开提交。
- WIP、fixup 提交不能进 main，合并前整理好分支历史。
- 不提交密钥、`.env`、日志和本机配置。

---

## 三、本地钩子

在仓库根目录执行一次：

```bash
git config core.hooksPath .githooks
```

| 钩子 | 作用 |
|---|---|
| commit-msg | 校验提交格式，Merge、Revert、fixup!、squash! 直接放行；整条信息里不能有对话链接 |
| pre-push | 不让直接推送 main |

---

## 四、PR 流程

1. 从 main 切分支，写好代码、测试和文档。
2. `git push -u origin <branch>`，打开 PR。
3. 等 CI 全绿、管理员审查。
4. 管理员用 merge commit 合并，删除分支。

规则：

- **PR 标题同样按提交格式写**，`pr-title` 检查会校验，合并后它就是 main 上的那条记录。
- PR 标题和描述里同样不能有对话链接，署名只用纯文字。
- 一次主要修改合成一个 PR，不要拆成很多个小 PR，同一个 PR 里按步骤分成几个提交。
- 作者不自己合并；自动化代理不合并、不打 tag。

### 服务端兜底

GitHub Free 下的私有仓库开不了分支保护，现在用三层办法代替：

1. 本地 `pre-push` 拦住直接推送 main。
2. `pr-title` 工作流校验 PR 标题格式，并检查标题和描述里没有对话链接。
3. `guard-main` 工作流：main 收到既不是 PR 合并、也不是 squash 合并的推送时变红。

以后升级 GitHub Pro 或仓库转公开，在 Settings → Branches 给 main 开启「Require a pull request」，并把 `pr-title` 设为必需检查，就有服务端强制了。

---

## 五、发版

整个仓库一个版本号，格式 `vMAJOR.MINOR.PATCH`。**在本机用 `scripts/release.py` 发版**，它按提交记录算版本号并写 `CHANGELOG.md`。

本机先准备一次：装好 git、Python 3 和 [GitHub CLI](https://cli.github.com/)，执行 `gh auth login` 登录对本仓库有写权限的账号。

在仓库根目录发版：

```bash
git switch main && git pull --ff-only
python scripts/release.py            # 预览下一个版本号和更新日志，不改任何东西
python scripts/release.py --yes      # 确认无误后执行
```

脚本依次做这些事：确认 main 上名字以 CI 开头的工作流最近一次都成功、最新提交上没有还在跑的；从最新 main 切出 `release/vX.Y.Z`，改版本号，在 `CHANGELOG.md` 顶部加上这次的更新日志；开 PR，标题 `chore(release): vX.Y.Z`，用 merge commit 合并；在合并提交上打带注释的 tag `vX.Y.Z` 并推送；最后建 GitHub Release。

版本号按上一个 tag 以来的提交上涨：

| 提交 | 版本变化 |
|---|---|
| `fix:`、`perf:`、`revert:`、`refactor:` | 修订号加 1，1.4.0 → 1.4.1 |
| `feat:` | 次版本号加 1，1.4.0 → 1.5.0 |
| 带 `!`，或正文写了 `BREAKING CHANGE:` | 主版本号加 1，1.4.0 → 2.0.0 |
| 只有 `docs:`、`chore:`、`ci:`、`test:`、`build:` | 不单独发版，跟下一次一起发 |

要指定版本号，用 `python scripts/release.py --as 1.0.0 --yes`，或者在任意提交正文里写 `Release-As: 1.0.0`。版本号默认只记在 tag 和 `CHANGELOG.md` 里；代码里也写了版本号的，把那个文件登记进 `scripts/release.json` 的 `version_files`，发版时会一起改。

规则：

- tag 只由 `scripts/release.py` 创建，不手动打，已发布的 tag 不移动、不删除。
- `CHANGELOG.md` 由脚本生成，要补充说明就在发版后编辑 GitHub Release。
- 只有管理员发版，自动化代理不发版、不打 tag。
- 紧急情况可以加 `--skip-ci-check` 跳过 CI 检查，但要在 Release 里写明原因。

---

## 六、代码与文案

### 文案不用括号解释说明

文档、README、界面文字和接口返回的提示，都不用括号补充说明。

- 补充的话改写成正常句子，或者用逗号分开写
- 标签里的单位、限定写成「外扩 · 米」「只显示这一次」这种
- 可以保留的只有：数量、编号、版本号这类数据，法律文书里的「以下简称」和公司全称，代码块里的真实代码，以及「昵称（姓名）」这类固定的显示格式

### 单个文件一般不超过 1000 行

超过 1000 行就按功能拆成几个文件，入口文件只留对外的导出和组装，别处的引用尽量不用改。拆分只搬代码、不改行为，和功能改动分开提交。

- 构建产物、第三方打包文件、数据文件、锁文件和二进制文件不算，写进 `.github/line-limit-ignore`，一行一个 glob；接入规范之前就超长的文件也列在里面，拆开后把那一行删掉
- 本地检查：`python3 scripts/check_lines.py`
- `line-limit` 检查在每个 PR 上跑，有文件超限就变红

### 共用的脚本不在这里改

`scripts/shared.sha256` 里列的文件，各仓库内容相同，在实验室的 infra 仓库改，改完会自动开 PR 更新过来。只在这里改，`line-limit` 检查会变红。

---

## 七、文档

改了行为、接口、配置或部署步骤，就在同一个 PR 里改文档。

### 放在哪里

| 内容 | 放在哪 |
|---|---|
| 是什么、怎么跑、目录里有什么 | `README.md` |
| 设计、部署、排查这类专题 | `docs/`，一个主题一篇 |

新文档要登记进 [README.md](README.md)，写一句它讲什么。同一件事只在一篇里写全，别处放链接。

### 必备内容

每篇开头用一两句说清讲什么、什么时候看。没实现、没上真机或没在线上验证的，紧接着写一行「状态」说明。

| 类型 | 要写到 |
|---|---|
| 目录的 README | 是什么，怎么跑，目录里有什么，相关文档的链接 |
| 运维步骤 | 前提，步骤，怎么算成功，怎么回滚 |

### 写法

- 文件名用小写英文加连字符，比如 `api-response.md`。
- 一篇只有一个一级标题，标题不跳级。
- 写现在是什么样和为什么这样，不写改了几轮、谁在哪天定的。过时的内容直接改掉，历史看 git 和 `CHANGELOG.md`。
- 没验证过的明说没验证，不写成事实。会变的数字写明是哪天的。
- 操作步骤用编号，写清在哪台机器上做、看到什么算成功。不能撤销的，在动手之前就写明。
- 引用别处时写链接加小节标题，不写第几节，标题编号一改就对不上了。
- 代码块写上语言，命令用 `bash`，示意图和输出用 `text`。
- 密钥、令牌、卡号和个人信息用 `<令牌>` 这样的占位，不放真的。

### 用词

- 句子短，一句说一件事，称呼读者用「你」。标点用全角，引号用「」，中文和英文、数字之间空一格。
- 界面上的名字照界面原样写，放在「」里，层级用箭头，比如「系统 → 设置」。
- 同一个东西只用一个叫法：

| 用 | 不用 |
|---|---|
| 账号 | 帐号、账户 |
| 登录 | 登陆 |
| 超级管理员 | 超管 |
| 其他 | 其它 |
| 令牌 | token，参数名除外 |
| Passkey | 通行密钥 |
| 两步验证，指登录时多验一次 | 双因素、2FA |
| 二次验证，指敏感操作前再验一次 | 二次确认 |

### 检查

`python3 scripts/check_docs.py` 检查文件名、标题、链接、代码块、括号、引号和目录登记，和行数检查一起在每个 PR 上跑。确实要例外的写进 `.github/docs-check-ignore`，一行一个 glob，后面可以跟规则名。接入这套规范之前就有的文档已经列在里面，改到哪篇就顺手改好、把那一行删掉。
