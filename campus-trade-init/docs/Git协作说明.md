# Git 协作说明

## 一、仓库

地址：`https://github.com/literallyccy/tuofu`（建好后确认）

私有仓库，仅组员可见。所有代码、文档、UML 源码都在里面。

---

## 二、第一次使用

### 1. 接受邀请

仓库建好后，组员会收到 GitHub 的邀请邮件，点 `Accept invitation`。
没有邮件的话，让管理员在 `Settings → Collaborators` 里再发一次。

### 2. 配置身份

```bash
git config --global user.name "你的名字"
git config --global user.email "你的GitHub邮箱"
```

### 3. 克隆

```bash
git clone https://github.com/literallyccy/tuofu.git
cd tuofu
```

### 4. 建自己的环境

仓库里不含虚拟环境和 `.env`，每个人本地各建一份：

```bash
cd campus-trade
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

`.env` 里的密钥问组长要，或者用 `.env.example` 里的开发默认值。

---

## 三、日常：随时上传自己的工作

每个人一条自己的分支，不要直接改 `main`。

### 第一次：建分支

```bash
git switch -c feat/你的名字
```

分支名用英文或拼音，例如 `feat/b-requirement`、`feat/c-frontend`。

### 每次改完

```bash
git add -A
git commit -m "做了什么"
git push -u origin feat/你的名字
```

`push` 之后你的改动就在 GitHub 上了，别人能看到，但还没进 `main`。

### 下次继续

```bash
git switch feat/你的名字
git pull          # 先同步，避免冲突
# 改代码
git add -A
git commit -m "..."
git push
```

**建议每天至少 push 一次**，哪怕只写了一半。代码在本地丢了没人救得了，推上去就不会丢。

---

## 四、合并到 main

`main` 只放能跑的代码。合并有两种方式：

### 方式一：自己在 GitHub 上开 Pull Request

1. 打开仓库，切到你的分支，点 `Contribute → Open pull request`
2. 标题写清做了什么，例如「B：用例图与滥用用例图」
3. 点 `Create pull request`
4. 管理员审核后点 `Merge`

### 方式二：管理员在本地合并

```bash
git switch main
git pull
git merge feat/你的名字
./.venv/bin/python campus-trade/manage.py test    # 合并前必须跑测试
git push
```

**无论哪种方式，合并前必须能通过 `manage.py test`。** 测试挂了就留在自己分支上修，不要合进 `main`。

---

## 五、冲突怎么办

冲突 = 你和别人改了同一个文件的同一处。

```bash
git pull
# 出现 CONFLICT 提示，打开冲突文件，会看到：
#   <<<<<<< HEAD
#   你的代码
#   =======
#   别人的代码
#   >>>>>>> feat/xxx
```

处理：

1. 手工删掉 `<<<<<<<`、`=======`、`>>>>>>>` 三行标记
2. 把两边的代码合成你想要的样子
3. `git add 冲突文件`
4. `git commit -m "解决冲突"`
5. `git push`

拿不准怎么合，先问改了那块的人，不要直接删掉对方的代码。

---

## 六、不要提交的东西

已经在 `.gitignore` 里排除，但提交前确认一下：

| 不要提交 | 原因 |
|---|---|
| `.env` | 含密钥 |
| `.venv/` | 几百 MB，每人本地自己建 |
| `__pycache__/` | 编译产物 |
| `*.zip`、`extracted/` | 课程素材，体积大，不属于小组产出 |

提交前用这个检查：

```bash
git status
```

看到 `.env` 或 `.venv` 出现在列表里，先停下来，说明 `.gitignore` 没生效。

---

## 七、常用命令速查

| 想干什么 | 命令 |
|---|---|
| 看当前改了什么 | `git status` |
| 看具体改了哪几行 | `git diff` |
| 看提交历史 | `git log --oneline --graph` |
| 撤销还没 commit 的改动 | `git restore 文件名` |
| 暂存刚改的文件 | `git add -A` |
| 提交 | `git commit -m "说明"` |
| 推上去 | `git push` |
| 拉最新的 | `git pull` |
| 切分支 | `git switch 分支名` |
| 看所有分支 | `git branch -a` |

---

## 八、时间线

| 时间 | 动作 |
|---|---|
| 12/7 | 仓库建好，四人接受邀请，各自建分支 |
| 12/8–12/12 | 每天 push 自己的分支 |
| 12/13 | 各自开 PR 或由管理员合并，`main` 上能跑通全部演示 |
| 12/14 | 从中期展示出发，切一个 `demo` 分支，不再改 |
