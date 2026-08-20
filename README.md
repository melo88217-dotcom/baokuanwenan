# 长春润美居装饰内容工作台

面向“长春润美居装饰 + 长春装修静姐（润美居）”双 IP 的本地内容工作台，结合 Obsidian 素材库和大模型生成品牌文案、短视频 GEO 作品描述及装修 GEO 长文。

品牌定位、双 IP 分工、内容支柱、命名规则和事实边界见 [品牌定位与文案规范](docs/brand-positioning.md)。后端以 `backend/app/brand_profile.py`、前端以 `frontend/src/data/brandProfile.ts` 作为品牌配置的单一事实源。

## 目录

- `backend/`: FastAPI + SQLite 后端，负责品牌资料约束、素材同步、检索、AI 生成、发布前质检和成品库。
- `frontend/`: React + Vite + TypeScript 前端，负责品牌化的桌面优先创作工作台。
- `scripts/`: 本地辅助脚本，例如 GitHub push 前隐私检查。

## 本地配置

复制 `.env.example` 为 `.env`，填入你的中转站 API 配置和 Obsidian 素材库路径。

真实密钥只放 `.env`，不要提交到 GitHub。

## 素材来源

后端按多素材源同步 Markdown，不再只依赖一个总目录：

- `OBSIDIAN_RAW_PATH`: Obsidian `raw/` 原始视频收藏、转录稿、文章摘录。
- `OBSIDIAN_SOURCES_PATH`: Obsidian `Wiki/sources/` 引用资料。
- `NICHE_COPY_KNOWLEDGE_PATH`: 细分领域爆款文案知识库。
- `CROSS_DOMAIN_KNOWLEDGE_PATH`: 跨领域爆款方法知识库。
- `COPY_FRAMEWORKS_PATH`: 项目本地爆款文案框架库，默认在 `backend/local_materials/frameworks/`。
- `LOCAL_DATA_DIR`: SQLite 缓存目录，不手动维护。

## 爆款文案参考与框架库

第一版把“原始爆款视频文案”和“AI 拆解后的可复用框架”分开存放：

- `HOT_COPY_REFERENCE_PATH`: 原始爆款视频文案参考目录，当前电脑使用 `C:/codex/codex/Obsidian-Wiki/raw/videos`。这里放别人爆过、值得拆解的原始视频文案、口播稿、转录稿。
- `COPY_FRAMEWORKS_PATH`: AI 拆解后的文案框架库，当前电脑使用 `C:/codex/codex/Obsidian-Wiki/wiki/copy-frameworks`。这里放已经结构化、可复用的框架 Markdown。

前端生成流程里的“框架”步骤支持四种模式：

- `AI 匹配`: 根据当前选题自动从框架库挑最相关框架。
- `自选框架`: 手动指定一个已收录框架。
- `随机灵感`: 从框架库随机抽取一个框架。
- `不用框架`: 只根据选题、表达设置和本地素材生成。

如果点击“提取框架”且未手动选择素材，后端会优先从 `HOT_COPY_REFERENCE_PATH` 中匹配原始视频文案进行拆解，并把结果保存到 `COPY_FRAMEWORKS_PATH`。

### 视频参考分析

第 3 步“框架”里的“分析参考视频”模块会扫描 `HOT_COPY_REFERENCE_PATH` 下的 `mp4/mov/mkv/webm/avi/m4v` 文件。点击“分析并生成框架”后流程为：

1. 用 `ffmpeg` 从原始视频中提取音频。
2. 优先调用 OpenAI 兼容的 `/audio/transcriptions` 接口转写，模型由 `OPENAI_TRANSCRIBE_MODEL` 控制，默认 `whisper-1`。
3. 如果 API 转写失败且本机安装了 `faster-whisper`，会尝试本地 Whisper 转写。
4. 转写稿保存到 `VIDEO_TRANSCRIPTS_PATH`，当前电脑使用 `C:/codex/codex/Obsidian-Wiki/wiki/sources/video-transcripts`。
5. AI 根据转写稿拆解可复用文案框架，并保存到 `COPY_FRAMEWORKS_PATH`。
6. 保存后自动同步素材索引，前端会切到“自选框架”并选中新生成的框架。

## 隐私规则

任何 push 到 GitHub 前必须先运行隐私检查，看到检查结果并确认后再推送。
