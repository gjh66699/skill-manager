# Skills Manager Logo & Animation Pack

透明背景（无底框）品牌资产包，配色为 **黑/白 + 暖金渐变（`#FFD038` → `#DF8400`）**。

## 目录结构

### `icons/` — 静态矢量图标
- `favicon.svg`：自适应浏览器标签图标（自动响应 `prefers-color-scheme: dark`）
- `favicon.ico`：传统多尺寸 ICO（含 48 / 32 / 16px）
- `logo-light.svg`：浅色背景主图标（`#0A0A0A` + 暖金）
- `logo-dark.svg`：深色背景主图标（`#FAFAFA` + 暖金）
- `logo-mono.svg`：纯单色自适应（`currentColor`）
- `wordmark-light.svg` / `wordmark-dark.svg`：图标 + `Skills Manager` 横版字标

### `png/` — 透明背景位图（用于桌面端图标、PWA、OpenGraph 等）
- `png/light/logo-light-{16,32,48,64,128,180,256,512}.png`
- `png/dark/logo-dark-{16,32,48,64,128,180,256,512}.png`

### `anim/` — 纯 SVG + CSS 动效（零 JS 依赖，各自带独立作用域 ID/类名，内联多个不会冲突）
- `logo-float-{light,dark}.svg`：呼吸浮叠 + 金面扫光循环（适合官网首屏 / 关于页 / 品牌展示）
- `logo-intro-{light,dark}.svg`：逐层落位入场后定格（适合启动页 / 登录页 / 开场动画）
- `logo-loading-{light,dark}.svg`：自下而上脉冲加载循环（适合替代转圈 Loading）
- `logo-hover-{light,dark}.svg`：悬停展开 + 金面扫光（适合导航栏 Logo）

> **接入提示**
> - `float` / `intro` / `loading` 可直接用 `<img src="...">` 或内联 `<svg>` 使用。
> - `hover` 必须**内联 `<svg>`**（或作为组件导入），不能用 `<img>`，因为浏览器在 `<img>` 中不会触发 `:hover`。
> - 所有动效 SVG 已内置 `@media (prefers-reduced-motion: reduce)` 无障碍支持。
