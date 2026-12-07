# Git 协作说明

main 保存全组共用的工程和已合并成果。每位成员在已分配的个人分支上提交，完成一项可检查的成果就向 main 发起拉取请求（PR）。文档、UML、代码和测试都按这个流程提交。

12 月 13 日晚统一验收中期成果；其他成员需要的模型、接口或文档可以提前合并。

## 第一次加入

接受仓库邀请。在 GitHub 仓库首页点「代码」，复制 HTTPS 地址。下面命令中的大写占位符分别替换为复制的地址和自己的实际分支名。

```sh
git clone REPOSITORY_URL campus-trade-work
cd campus-trade-work
git switch YOUR_BRANCH
git merge origin/main
```

最后一步把初始骨架同步到个人分支。运行工程见[项目 README](../README.md)。

## 日常提交

先用 `git branch --show-current` 确认当前是个人分支。提交前用 `git status` 查看改动，只添加本次成果。例如更新安全需求清单时，从仓库根目录执行：

```sh
git add docs/03-安全需求清单.md
git commit -m "补充订单取消场景的安全需求"
git push
```

克隆后切到已有远端分支时，Git 通常会自动建立跟踪关系。若首次推送提示未设置上游，执行 `git push -u origin HEAD`。个人 .env、虚拟环境和系统生成的 .DS_Store、以 ._ 开头的文件都不要提交。

## 网页上传文档和 UML

在仓库首页切到自己的分支，进入 `docs/` 或 `docs/uml/`，点「添加文件」→「上传文件」，选择文件后确认提交到当前个人分支。接着按下一节创建 PR。

## 合并到 main

1. 推送个人分支后，在 GitHub 打开「拉取请求」→「新建拉取请求」。
2. 基准分支选择 main，比较分支选择自己的分支。检查差异，确认只包含本次要交付的内容。
3. 标题写清成果，例如「补充下单与取消订单的用例图」。说明改了哪些文件、如何检查。代码改动附测试结果，设计稿注明对应需求。
4. 由组长检查并合并。需要修改时，继续提交到同一个人分支，原 PR 会自动更新。个人分支后续还要使用，合并后保留该分支。

## 同步其他成员的成果

合并 PR 后或开始下一项任务前，在已提交本地改动的个人分支上执行：

```sh
git fetch origin
git merge origin/main
git push
```

遇到冲突时，用 `git status` 查看涉及的文件，与修改同一处的成员确认最终内容，编辑后用 `git add 文件路径` 标记已解决，再执行 `git commit` 和 `git push`。
