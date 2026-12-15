# 科学点读馆 · Science Reading Hall

把 Science Journal for Kids and Teens 的科学文章做成适合儿童阅读的中英双语点读课程。目录现收录 **389 篇文章**，其中 **69 篇已有完整点读课程**；其余条目可查看官网原文，尚没有点读课程。

## 下载使用

需要安装 Git。克隆仓库后，打开 `science-reading-hall/site/index.html`：

```sh
git clone https://github.com/chaogevision/science-reading-hall.git
```

在桌面浏览器打开上述文件。保留 `site` 文件夹及其中的全部内容，图片和音频都在本地。选中首页的「只看可点读」可查看已完成课程。阅读课程、点读和听段落音频不需要联网；点击「查看原文」或「下载 PDF」会连接 SJK 官网。

各课的逐词录音放在 `site/assets/shared-word-audio/` 中共享；段落朗读和词汇录音仍由课程各自携带。请保留整个 `site` 文件夹，不要单独复制某篇课程文件夹。维护者可用 `tools/package_lesson.py` 把单篇课程及其所需共享音频一起打包。

已验证的浏览器证据来自桌面 Chromium 和平板模拟视口；不代表实体 iPad 或 Safari 离线使用已通过验收。

## 项目内容

- `site/`：可以直接打开的网站、69 篇课程和本地音频。
- `corpus/`：389 篇目录、来源、中文名称、已接入记录及对应验收报告。
- `tools/`：目录构建、课程素材处理、朗读生成和浏览器验收工具。
- `docs/ATTRIBUTION.md`：按课程列出的原文和素材来源。
- `docs/OFFLINE-REPOSITORY-PLAN.md`：仓库体积、音频方案和后续扩展建议。

仓库保留完整可用的已验收课程；不收录本机 PDF 下载缓存、临时文件、制作中的未验收草稿、模型和依赖目录。需要继续制作新文章时，请从目录中的官方链接获取学生版 PDF，并参照公开的 [kids-science-notebook 制作工具](https://github.com/chaogevision/kids-science-notebook)。制作新课程涉及联网、额外软件和素材生成，不是克隆后离线阅读的前提。

## 开发和验收

仅重建目录需要 Python 3.11+：

```sh
python3 -B tools/build_library.py
```

要执行浏览器验收，安装 Node.js 20+、本仓库开发依赖及 Playwright Chromium：

```sh
npm install
npx playwright install chromium
node tools/verify_library.mjs
```

也可通过 `CHROMIUM_EXECUTABLE_PATH` 指向本机兼容的 Chromium。课程制作工具默认在本仓库同级的 `kids-science-notebook`，也可设置 `KIDS_SCIENCE_SKILL`；语音工具还支持 `--skill`。音频生成调用 Edge TTS，Python 合成工具当前使用 `fcntl`，制作工具链尚未在所有平台验证。

新增课程先按原流程制作并通过课程验收，再执行 `python3 -B tools/build_library.py --prepare-shared <slug>`。命令会输出独立候选目录和复验命令。查看截图并通过复验后，用 `python3 -B tools/build_library.py --accept <slug> <原课程报告> --shared-report <候选报告>` 接入；目录构建会核对课程和共享音频的验收摘要。`python3 -B tools/package_library.py` 可制作完整离线包，单篇打包可用 `python3 -B tools/package_lesson.py <slug> --output <文件名.zip>`。

2026-12-15 的迁移验收中，69 篇均通过 34 项课程与音频检查，66 篇通过全部七种宽度的布局检查。另有 3 篇在原版就存在 320 像素宽视口下的场景热点重叠，迁移后经对照保持一致；不作为新课程验收的例外。详见 [离线仓库与扩展方案](docs/OFFLINE-REPOSITORY-PLAN.md)。

## 来源与许可

项目自己的代码采用 [MIT License](LICENSE)，与 [kids-science-notebook](https://github.com/chaogevision/kids-science-notebook) 一致。课程中的 SJK 原文及图表、另行署名的第三方图片、翻译、插画和生成音频有各自的来源与适用条款，不因本仓库代码使用 MIT 就自动成为 MIT 素材。

SJK 对其发布的作品一般采用 CC BY 许可，须保留署名，另有标注的内容依其具体条款；课程页和 [素材清单](docs/ATTRIBUTION.md) 保存了原文及已记录的第三方素材来源。请参考 [SJK 内容许可](https://www.sciencejournalforkids.org/content-license.html)。

课程音频使用 Microsoft Edge TTS 生成。`edge-tts` 客户端的开源许可并不自动确认微软服务生成音频的再分发授权，公开使用这些音频前请核对适用条款；使用者不能仅凭本仓库的代码许可推定音频获得 MIT 授权。
