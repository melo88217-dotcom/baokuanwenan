# 爆款文案工作台

单人本地版通用选题爆款文案生成工作台，结合 Obsidian 素材库和大模型生成可发布内容。

## 目录

- `backend/`: FastAPI + SQLite 后端，负责素材同步、检索、AI 生成、发布前质检和成品库。
- `frontend/`: React + Vite + TypeScript 前端，负责桌面优先的创作工作台。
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

## 隐私规则

任何 push 到 GitHub 前必须先运行隐私检查，看到检查结果并确认后再推送。
