# 新功能开发前的版本存档

存档日期：2026-10-15。

Git 标签：`checkpoint-2026-10-15`。这是当前代码的存档，不表示本次重新完成了功能验收。

存档包含主项目代码、前端、启动文件、依赖清单、测试、文档及根目录中的验收记录。
Cookie、下载媒体、缓存、日志、抓取的网页和本机运行环境不进入 Git；这些现有文件仍保留在电脑上。
Git 回滚恢复代码，不恢复依赖安装状态或外部平台接口。

## 后续开发

建议从当前存档建立开发分支：

```powershell
git switch -c feature/next-development
```

## 恢复此版本，同时保留新功能的工作

如果存在未提交修改，先保存它们（包含未跟踪文件，不包含被忽略的 Cookie 和媒体）：

```powershell
git stash push -u -m "Save work before restoring checkpoint"
```

然后从存档建立恢复分支，不改写原开发分支的提交：

```powershell
git switch -c recovery/checkpoint-2026-10-15 checkpoint-2026-10-15
```

如果该恢复分支已经存在，请使用其他新分支名，或在工作区干净时直接切换到该分支。
切换后重启软件以加载恢复的代码。

## 独立参考仓库

这两个目录有各自的 Git 仓库，主程序没有将其作为运行服务接入；本次不将其嵌套提交，也不修改它们。
存档时两个参考仓库的工作区均干净：

- `cobalt`：`a636575b09de1fc55d9b8cd98cac88f5f2f16b42`
- `Douyin_TikTok_Download_API`：`4f0bed8483c35a980315d9c7b3a1d4a1119ad2b2`

前端验收依赖的开发工具安装清单保存在 `.backend-tools/package.json` 和对应锁文件中；实际依赖目录不进入 Git。
