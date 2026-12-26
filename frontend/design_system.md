---
name: "Naiwa Archive Design System"
description: "Minimalist monochrome light theme (#FFFFFF page, #F2F2F7 subelements, #1D1D1F ink) with a single yellow (#F5C518) highlight color for 奶蛙档案馆."
---

## Overview

奶蛙档案馆 (NAIWA ARCHIVE) is a crisp, restrained visual archive celebrating cute milk frog ("奶蛙") illustrations, classic memes, and artistic variations. The aesthetic pairs **Gallery Minimalism** with **Archival Catalog** clarity: a clean `#FFFFFF` canvas and pure monochrome `#1D1D1F` ink keep the UI quiet so colorful frog artwork stands out, with **Yellow (`#F5C518`)** for first place in the ranking, and **Red (`#BA1A1A`)** for the heart of a liked image.

Every screen is one responsive page. Below `768px` it switches to the phone layout. The desktop layout is designed at `1280px` and the phone layout at `390px`. The system prioritizes generous breathing room, crisp typographic hierarchy, and clean image-first cards with minimal metadata.

## Colors

The palette is intentionally restrained: white page, `#F2F2F7` subelements, `#1D1D1F` ink, `#6A6A6F` secondary text, and **Yellow (`#F5C518`)** as the highlight.

- **Primary:** Monochrome ink (`#1D1D1F`) for active filter pills, primary actions, and selected navigation states.
- **Secondary (Highlight):** Vibrant yellow (`#F5C518`) paired with dark ink (`#1D1D1F`) for first place in the ranking. On a selected image, 点赞 is white and 详细 is dark. When 点赞 is on, it turns red (`#BA1A1A`), like the heart of a liked image.
- **Surface & Containers:** `#FFFFFF` page and cards; `#F2F2F7` for search bars, selected tabs, tags and empty panels; `#C7C7CC` for button outlines.
- **Podium:** `#F5C518` first, `#E2E5EC` second, `#E6B48F` third.

The main colours are CSS variables in [base.css](./src/styles/base.css), such as `--ink` and `--accent`.

```yaml
colors:
  accent: "#F5C518"
  light:
    primary: "#1D1D1F"
    on-primary: "#FFFFFF"
    primary-container: "#3A3A3C"
    on-primary-container: "#F5F5F7"
    secondary: "#F5C518"
    on-secondary: "#1D1D1F"
    secondary-container: "#FEF08A"
    on-secondary-container: "#1D1D1F"
    error: "#BA1A1A"
    on-error: "#FFFFFF"
    error-container: "#FFDAD6"
    on-error-container: "#93000A"
    background: "#FFFFFF"
    on-background: "#1D1D1F"
    surface: "#FFFFFF"
    surface-dim: "#D6D6DC"
    surface-bright: "#FFFFFF"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F2F2F7"
    surface-container: "#F2F2F7"
    surface-container-high: "#F2F2F7"
    surface-container-highest: "#F2F2F7"
    on-surface: "#1D1D1F"
    surface-variant: "#F2F2F7"
    on-surface-variant: "#6A6A6F"
    outline: "#747478"
    outline-variant: "#C7C7CC"
    inverse-surface: "#2C2C2E"
    inverse-on-surface: "#F5F5F7"
    inverse-primary: "#F5C518"
```

## Typography

Clean, modern, gallery-ready typography. The system specifies **TencentSans** (Tencent Sans) as the primary sans-serif, paired with **Inter** and **Noto Sans SC** as the Google Fonts fallback. Podium numbers use **Anton**.

The TencentSans font file is not included, so the pages currently show Inter and Noto Sans SC.

The styles from `headline-lg` to `label-md` are CSS classes with the same names in [base.css](./src/styles/base.css).

The landing page uses heavier headings than the archive pages: weight 900, `72px` on desktop and `40px` on phone. Its closing heading gets smaller in a low or narrow window. Its category names are up to `100px` on desktop and `38px` on phone, and they shrink with the window so that the section fits one screen. The login and sign-up pages use the same weight. The title above a form is `64px` on desktop and `40px` on phone, and the title of a closing message is `104px` and `44px`.

```yaml
typography:
  podium-number:
    fontFamily: "Anton"
    fontWeight: 400
  display-lg:
    fontFamily: "TencentSans"
    fontSize: 36px
    fontWeight: 700
    lineHeight: 44px
    letterSpacing: -0.75px
  display-lg-mobile:
    fontFamily: "TencentSans"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 34px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "TencentSans"
    fontSize: 24px
    fontWeight: 700
    lineHeight: 30px
    letterSpacing: -0.4px
  headline-md:
    fontFamily: "TencentSans"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: -0.25px
  title-md:
    fontFamily: "TencentSans"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: -0.1px
  body-lg:
    fontFamily: "TencentSans"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 22px
    letterSpacing: 0px
  body-md:
    fontFamily: "TencentSans"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "TencentSans"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  label-md:
    fontFamily: "TencentSans"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.1px
  label-sm:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.4px
```

## Layout & Spacing

Desktop galleries use up to four masonry columns; phone galleries use two, or three from about `716px`, with a `12px` gutter and `16px` page margins. A `4px` base step keeps controls aligned.

On the archive pages, everything that can be pressed has an area of at least `44px` by `44px` on phones and is at least `36px` high on desktop, even if it looks smaller. A tablet or a phone held sideways is wide enough for the desktop layout. On phones, text fields use `16px` text, because an iPhone zooms into any field with smaller text. Bars and sheets at the bottom edge stay clear of the home indicator with `env(safe-area-inset-bottom)`.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 12px
  gutter-lg: 16px
  gutter-xl: 24px
  section: 32px
  page-margin: 16px
```

## Elevation & Depth

Mostly flat. Images sit directly on the white page with a very light shadow (`0 1px 2px` at 5% black) and no grey border. Dialogs and sheets are white over a 60% ink overlay.

## Shapes

Softly rounded `16px` (`rounded-md`) archival cards give artwork a friendly, collectible feel, while search inputs and filter chips use full `9999px` (`rounded-full`) pill radii. **Concentric corner rule:** every nested rounded element must match the outer curvature (`inner radius = outer radius - padding`, or flush `overflow-hidden` sharing the outer radius). For example, a `16px` (`rounded-md`) card with `8px` (`p-gutter-sm`) padding pairs with an `8px` (`rounded-sm`) inner image, and a `16px` (`rounded-md`) container with `4px` (`p-gutter-xs`) padding pairs with `12px` (`rounded`) items.

```yaml
rounded:
  sm: 8px
  DEFAULT: 12px
  md: 16px
  lg: 20px
  xl: 24px
  full: 9999px
```

## Motion & Micro-interaction

网站和管理端共用 `styles/loading.css`。等待超过 `200ms` 时，骨架、等待标记和按钮下方的短线用 `160ms` 淡入。数据一到就显示，不等动画结束。骨架按图片、头像或文字的形状留位，明暗变化两轮后保持静止。缩略图等过 `200ms` 才到时，用 `180ms` 淡入。切换搜索词或分类时保留原图，只在标题处提示正在查找。请求失败时移除等待提示。

有明确总数的任务按实际完成数更新。管理端进度条用 `180ms` 过渡，读屏软件直接读取原生进度。强制颜色模式显示原生进度条。导览刻度按实际播放位置用 `260ms` 更新，密码强度条按当前等级用 `240ms` 展开或收回。开启“减少动态效果”后直接显示静态占位、等待状态和最新进度。

网站和管理端的按钮、图标、链接和选项在按下时用 `100ms` 到 `120ms` 给出反馈。松开后，缩小的图标、图片和按钮用 `180ms` 到 `200ms` 轻微回弹。共用曲线是 `--press-ease`。图片墙只缩小图片，整张卡片都能点。表格行和菜单项保持原位，图表只改变明暗。

鼠标等支持悬停的精细指针移入或移出时，底色、文字和边框通常用 `160ms` 过渡。触屏点按后不保留悬停效果。键盘焦点框立即出现，光晕和底色可以随后变化。滚动容器里的焦点框向内画，避免被边缘裁掉。

触摸和手写笔按下时就显示反馈，滑动、取消或第二根手指落下时撤销。按钮响应空格和回车，链接响应回车，复选框响应空格。移开焦点或切走窗口时结束按压。开启“减少动态效果”时用颜色、明暗或选中标记表示状态，省去按压缩放和回弹。

禁用的控件减淡，移入和按下时不再高亮或缩放。按钮等待响应时结束按压，保留焦点和进度提示。请求结束后按当前焦点和指针位置恢复外观。强制颜色模式沿用系统焦点框配色和原生复选框。

桌面顶栏和手机底部导航的选中背景用 `360ms` 滑到新位置，途中略微拉长，落下时回弹。连续点按时从当前位置转向，链接的点击范围保持不变。桌面右侧的账号按钮单独高亮。首次打开、重复点按当前项或开启“减少动态效果”时，选中背景直接就位。

按下导航按钮的反馈用 `120ms`。键盘选中导航链接后，焦点跟随到新页面的同一项。

在主导航里切换栏目时，正文按栏目顺序从左侧或右侧移入 `8px`，持续 `260ms`。导航和浮层留在原位。管理端等数据就绪后再移动正文。首次打开、筛选、前进、返回和开启“减少动态效果”时直接显示。

回到顶部或移到操作区时，按距离在 `280ms` 到 `480ms` 内减速到位。触摸、滚轮和按键都能中断。榜单和后台图片表只在到顶后收起。开启“减少动态效果”时直接定位。普通滚动沿用浏览器的惯性和缩放。

输入框获得焦点时，轮廓立即出现，底色和外圈用 `120ms` 到 `160ms` 过渡。显示密码和切换导览播放状态时，图标在原位用 `120ms` 交替淡入淡出。评论排序的下划线用 `200ms` 移到选中项下方。

清空搜索的图标出现和候选项选中的反馈用 `120ms`。提示列表首次出现时从搜索框下方展开，在 `220ms` 内从 98% 放大并向下移动 `4px`，前 `180ms` 淡入。继续输入时直接更新选项。方向键只滚动候选列表，按 Esc 收起提示并保留输入。搜索提示和管理端选单收起时立即停止响应，画面用 `120ms` 淡出。拼音选字时把方向键和回车留给输入法。

在探索页和点赞记录里搜索时，等新结果就绪后，说明、图片和空状态一起向上移动 `5px` 并淡入，持续 `240ms`。连续输入时沿用正在播放的过渡。图片和顺序没变、追加图片或从详情返回时不重播。开启“减少动态效果”后，搜索框和结果都直接切换。

通过链接进入图片墙时，只让屏幕内的缩略图从 98% 放大并淡入，持续 `260ms`。相邻图片间隔 `18ms`，最多延后 `54ms`。追加图片时仅处理新进入视口的部分。慢图到达时改用 `180ms` 淡入。鼠标悬停或键盘聚焦时图片略微放大，按下时立即响应。整个过程里卡片的位置、点击范围和焦点框保持不变。刷新、返回、调整窗口大小和关闭“减少动态效果”时不重播。

进入“我的”时，头像、昵称和编辑按钮一起上移 `6px` 并淡入，持续 `260ms`。点赞记录标题或空状态晚 `18ms` 出现。未登录时，登录和注册入口一起出现。头像网格里的图片随面板放大到位，选框保持原尺寸。搜索点赞记录和关闭编辑面板时，个人资料保持原位。

打开“编辑资料”或直接点头像时，手机面板从底部滑入，桌面对话框从 95% 放大并淡入，均用 `300ms`。遮罩同步淡入，持续 `240ms`。进入下一项时，标题和内容从右侧移入 `18px`，返回时从左侧移入，面板从当前高度同步调整，持续 `240ms`。按压按钮用 `120ms`，头像选框用 `200ms`。关闭时立即移除表单，遮罩用 `150ms` 淡出，焦点回到原来的按钮。开启“减少动态效果”时直接切换。

探索页的卡片按压和操作按钮变色用 `120ms`。底色从触点扩散，持续 `220ms`。点赞和详细一起淡入，持续 `180ms`，按钮背景从中间展开，持续 `260ms`。底色只覆盖图片，按钮出现时就可以点。

点进详情或打开相似图片时，大图用 `320ms` 从 97% 放大到完整尺寸。信息晚 `60ms` 从靠近图片的一侧移入 `8px` 并淡入，持续 `240ms`。刷新、前进和返回时不重播。预览图先到时，等原图就绪再用 `160ms` 淡出预览，两张图共用同一位置。原图加载失败时继续显示预览。返回、点赞、标签、系列和保存等操作在原位反馈，持续 `120ms` 到 `160ms`。

示例图库里，切换最热和最新时只让屏幕内换了位置的评论原地淡入。展开回复、发布评论或回复时，只让新增内容上移 `5px` 并淡入，持续 `240ms`。同时出现多条时依次间隔 `18ms`，最多延后 `54ms`。回复框用 `220ms` 淡入，打开时即可输入。赞踩图标用 `180ms` 缩放，评论顺序保持不变。取消、收起和删除立即生效。

评论菜单从“更多”按钮旁展开，持续 `260ms`。按 Esc 收起时，菜单内的焦点回到“更多”。登录提示框在 `300ms` 内从 95% 放大，提示和背景一起用 `240ms` 淡入。关闭时立即交还焦点和点击，支持顶层过渡的浏览器还会在 `150ms` 内淡出提示框。开启“减少动态效果”后，以上状态直接切换。

首页开场用 `460ms` 展开整组图片。单张图片从中心飞到窗口边缘仍需 `44s`。切换合集时，圆环随选择方向转动 18 度，刻度和箭头在同一段 `360ms` 内到位。点开图片时，预览从点按方向移入。预览和登录卡片用 `300ms` 放大，前 `160ms` 淡入。登录卡片上的奶蛙用 `360ms` 从底部舒展。导览的步骤说明用 `220ms` 淡入。

登录表单从左侧、注册和找回密码表单从右侧移入 `12px`，在 `300ms` 内淡入。九只奶蛙稍后分组出现，最后一组在 `480ms` 时到位。登录或注册成功后，奶蛙轻跳一次。欢迎语或恢复码先出现，后续操作晚 `60ms` 淡入。按下按钮和密码强度变色用 `120ms`。

首页圆环随手指横向转动。松手后按速度滑行，最多用 `320ms` 滑过两张。停住 `90ms` 再松手、手势取消或开启“减少动态效果”时省去惯性。预览横滑满 `32px` 才换图，短滑用 `160ms` 回位。竖滑、双指缩放和屏幕两侧各 `24px` 留给浏览器。手机导览等步骤条滑停后再切换视频。

网站和管理端共用 `styles/notices.css`。独立提示用 `180ms` 上移 `4px` 并淡入。复制结果、点赞失败和举报反馈只替换操作处的文字，用 `160ms` 上移 `2px` 并淡入。表单错误区保留原有的读屏关联，按文字行数用 `200ms` 展开。错误清除后收起，键盘焦点留在输入框。

管理端共用的对话框从 97% 放大，持续 `300ms`，遮罩和内容一起用 `240ms` 淡入。筛选和标签选单按可用空间向上或向下展开，持续 `200ms`。图表提示用 `160ms` 放大。批量操作栏用 `220ms` 上移 `6px` 并淡入。

管理端通过链接进入页面或切换分组时，每组只检查前八项。屏幕内的表格行和卡片原地淡入，缩略图从 98% 放大并上移 `4px`，持续 `260ms`。相邻项间隔 `20ms`，最多延后 `60ms`。刷新、返回、输入搜索词和后台轮询时不重播。

管理端复选框用对勾表示选中，横线表示部分选中。标记用 `120ms` 淡入淡出、`220ms` 放大到位，行底色同步变化。强制颜色模式下使用系统复选框。上传时选择合集和文件保留系统选择器。

管理端底部消息从 97% 放大，用 `260ms` 上移 `8px`，前 `180ms` 淡入。普通消息显示 6 秒，需要确认的消息等用户操作。进度变化只更新数字和进度条。同一条消息随弹窗关闭移回页面时不重播。关闭时立即停用按钮，消息用 `140ms` 下移 `4px` 并淡出，下一条消息可以随时接替。开启“减少动态效果”时以上提示直接切换。

页面打开后开启“减少动态效果”，合集停止自动切换，导览暂停播放，奶蛙停止眨眼和跟随视线。仍可手动播放导览。密码框获得焦点时，奶蛙会立即闭眼。

分类页的两排趋势和合集按排淡入，持续 `240ms`，每排相隔 `18ms`。两排趋势在桌面上每个话题分别移动 `13s` 和 `18s`，在手机上分别为 `24s` 和 `33s`。

按住话题时暂停这一排，横滑时从手指按住的位置接手，竖滑后继续播放。合集接近卡片边缘时轻轻吸附。连续点箭头时，每次从上一个目标继续前进或后退。开启“减少动态效果”后，合集关闭吸附，箭头直接定位。

选择话题或合集时，文字和底色用 `120ms` 切换，话题边框和合集封面外框分别用 `160ms` 和 `180ms` 变色。等待新结果时保留原来的图片。新图片到达后，图片墙用 `240ms` 淡入。追加图片、刷新和从详情返回时不重复播放。按下话题、合集或翻页箭头的反馈用 `120ms`。

排行页先显示冠军照片，再显示两侧照片和列表缩略图。图片用 `260ms` 上移 `6px` 并淡入，点击范围保持原位。点赞和取消点赞时，爱心在 `180ms` 内改变大小，名次不变。按“查看剩下”后，焦点移到第 24 名，只给屏幕内新增的缩略图播放入场动效。相邻项间隔 `18ms`，最多延后 `54ms`。按“跳转上方”后，到达顶部才收起榜单，中途接手滚动可以继续看完整榜单。

开启“减少动态效果”后，话题停止自动移动，筛选和展开榜单直接显示结果。领奖台的光效保留静态底色，回到顶部时直接定位。

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 220ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Tone of voice:** Warm, curator-like, lightly playful. Copy feels like an affectionate museum catalog for frog memes and art—concise and never corporate.
- **Terminology:** Always use **奶蛙** (for entries), **档案馆** (for the archive), **收录** (for cataloged items), and **点赞** (for likes). A liked image also stays in 我的, on every device, so there is no 收藏. **评论** are comments, and only the demo library has them. **用户 ID** and **恢复码** are the two things that a visitor has to keep.
- **Names of images:** the pages call an image by its name. When it has none, its code takes the place, such as NW-000029. Two images can have the same name, so the page of an image also shows the code.
- **Numbers:** All like counts and catalog numbers use `tabular-nums` so counts align cleanly across cards.
- **Empty & interactive states:** Clear feedback when toggling likes or switching filters.

## Components

- **Button:** outline only, no fill: `1px #C7C7CC` border, pill shape, at least `110px` wide, `38px` high on desktop and `44px` on phone. Two buttons are filled with ink, because each is the main task at its place: 保存原图 on the page of an image and 登录 in the dialog that asks a visitor to sign in.
- **Quick double press:** if the first press changes what is under the finger, a second press within half a second does not count. So two quick presses on an image open it, and never press 点赞 by accident or open a similar image. After half a second, a press on 点赞 counts. On the 探索 page, two quick presses show the actions of the image, and a quick press on the next image shows the actions of that one.
- **Liked images (点赞记录):** the profile shows them under one heading with their number, the newest like first. When a visitor takes a like back on the page of an image, the image leaves the list. A second press puts it back in the same place.
- **Landing page (首页):** floating 奶蛙 pictures around the title, a turning ring with ten pictures per category, a video tour in seven steps, and a closing line-up. The category section fills the screen and stays in place while the visitor scrolls. Each scroll, swipe or arrow key moves to the next name, and after the last name the page moves on to the tour. While the visitor keeps scrolling without a pause, the name changes every `500ms`. A click on a picture in the ring enlarges it, and the next click or scroll closes it. On the keyboard, Tab or the left and right arrow keys choose a picture, Enter enlarges it, and Escape closes it. In the tour, the left and right arrow keys go one step back or forward. The last name, 查看分类, shows a sign-in card with a 登录 button. The closing heading, button and line-up fit on one screen. On desktop, the header stays at the top. It has the logo, 分类 / 导览 / 合影 for the parts of the page, and 进入档案馆, which opens the login page. On phones there is no header, and 进入档案馆 stays at the bottom of the screen except during the tour.
- **Login page (登录) and sign-up page (注册):** nine 奶蛙 stand around a form or a closing message. A visitor signs up with a nickname and a password, and gets a user ID and a recovery code. The page shows the code only once, with 复制 and 存成文件 below it. The login form asks for the user ID and the password. It fills in the ID that was used last on the device, and also accepts 小蛙#12. 先逛逛 lets a visitor in without an account. The 找回密码 form, with the address `/login?recover`, asks for the ID, the recovery code and a new password. The eyes of the nine follow the pointer and the text cursor. They shut their eyes in the password field, and one of them peeks when the password is shown. When a field is wrong, they shake their heads, and the field gets a `2px` red outline with a message below it. Fields and buttons are `48px` high on desktop and `52px` on phone. On phones, the button of the closing message sits at the bottom of the screen.
- **Header, desktop:** logo, 探索 / 分类 / 排行, search, account button. The account button shows the avatar and the name of the account, or 登录 without an account.
- **Header, phone:** only the search box. Navigation is the bar at the bottom with 探索, 分类, 排行 and 我的. The icon of 我的 is the visitor's avatar. On phones and on desktop, a press on the link of the open page goes to its top. At the end of the images on the 探索 page, 跳转上方 does the same.
- **Visitor without an account:** can look at, search, share and save every image. A press on 点赞 opens a small dialog with 登录 and 注册一个账号. After that, the visitor is back at the same place, and the image is liked. In the demo library, a press on 赞, 踩 or 回复 at a comment opens the same dialog. Without an account, 我的 shows the same two buttons.
- **Search:** `#F2F2F7` pill. While the visitor types, its border is ink and its background white. On the 探索 page, the images change `250ms` after the last letter. On the profile, where the search looks only at the liked images, they change with every letter. With pinyin, they change when the visitor has chosen the characters. On the 分类 and 排行 pages, Enter opens the 探索 page with the result. The search looks at codes, names, tags and series. A code works in any usual spelling, such as `15`, `NW-000015` or 编号 15. Words that fit every image, such as 奶蛙 and 表情包, make no difference. The page looks for the whole text first, because it may be a name. When nothing fits, an image has to fit all words, as in 经典 奔跑. When a single Chinese word finds nothing, the page drops its last character until something fits, and says so. So 圣诞节快乐 finds the image for 圣诞节. If nothing is found at all, the page offers the tags with the most images.
- **Image mark:** on the 探索 and 分类 pages, a liked image has a red heart on a white circle of `24px` in its top right corner.
- **Image actions:** on the 探索 page, the first tap on an image tints it and shows 点赞 and 详细. The page scrolls until both are clear of the bar at the bottom. Only 详细 opens the page of the image. A tap on the tint puts the buttons away. The buttons look `32px` high on desktop and `36px` on phone. On the other pages, the first tap opens the page of the image.
- **Page of an image (图片详情):** every image has a page of its own, with an address such as `/picture/NW-000029`. The name of the image is its heading, with the code in small grey letters above it. Without a name, the code is the heading. The image is always whole, and a small file grows to at most `1.8` times its size. Its place is reserved before it loads, here and on all other pages. Only a visitor who opens the address directly sees a square place first, until the API answers. Until the original has loaded, its preview is in the same place. On desktop, the image is on the left. A panel of `388px` on the right has 点赞, the tags, 收录在 with the series, and 档案信息 with 收录时间, 所属系列 and 分辨率. An image without a series has no 收录在 and no 所属系列. 复制图片 and 保存原图 stay at the bottom of the panel. In a window of `960px` or less, the panel is below the image, except in a low window such as a phone held sideways. On phones, the page has no search box and no tabs. The bar at the top has the back button and the code. When the code is also the heading, the bar shows it only after the heading has scrolled away. 分享 and 保存原图 stay at the bottom of the screen, except while somebody writes a comment in the demo library. In WeChat and QQ, 长按图片，可以保存或发给朋友 takes their place. 保存原图 answers with 正在保存…. The tags and the series open the 分类 page with that choice. Below are 相似的奶蛙, 15 images on desktop, in five columns or more, and 12 in two columns on phones. When too few are related, the most liked ones follow them. These images have no hearts. In the demo library, 评论 come before 相似的奶蛙. The back button and Escape go back one step, like the back gesture. For a visitor who came directly, they lead to 探索. A code that doesn't exist shows 没有找到这张图片.
- **Comments (评论):** they show only in the demo library, and only with `bun run dev:demo`, because the API has no comments yet. The website and `bun run dev` don't mention them. 最热 and 最新 choose the order. The visitor's own comments are always on top. A comment has up to 300 characters. Enter sends it, and Shift and Enter start a new line. Two replies show at first, and a line such as 共 5 条回复，点击查看 shows all. 赞 and 踩 exclude each other. The button with three dots has 删除 on the visitor's own comments and 举报 on the samples, which changes to 已举报. Without an account, 登录以后就能评论 takes the place of the field. A comment that the visitor didn't finish is still in the field when they come back. Nothing of this is saved. After a reload, or when the account changes, only the samples are left.
- **Topics (趋势):** the tags of the library, at most 40, as pills in two rows, `58px` high, each with a small round image and a name. The tags with the most images come first. The rows move by themselves in opposite directions and fade out at both ends. A row stops while the mouse is on it. After a touch, a sideways scroll or the Tab key, it stays where it is, and the visitor moves it. Both rows stop while a topic or a collection is chosen. With fewer than eight pills, there is one row that doesn't move. The chosen pill is ink with white text. 全部图片 shows every image. The round image is the most liked one with that tag that no earlier topic uses. Topics share an image only when there is no other. [categories.ts](./src/data/categories.ts) chooses it.
- **Collections (分类合集):** the series of the library in one strip. Each card has the three most liked images of its series, its name and its count. On desktop, the arrows move the strip by one card, and from either end they lead to the other. The strip fades out on the right, where more cards follow. When all cards fit, the arrows and the fade are gone. On phones, the visitor swipes. The chosen card has a `2px` ink ring.
- **One choice at a time:** a topic replaces a collection, and a collection replaces a topic. The heading above the images names the choice and counts its images. A second press on the choice brings all images back, and so do 全部图片 and 看全部图片. Two quick presses count as one. When a visitor comes with a choice, through an address, a link or the way back, the row moves until the choice is in view.
- **Podium:** three coloured blocks with the picture on top, the name, the rank in Anton, then the like button. No leading zeros. The picture, the name and the block open the page of the image. A like changes the number at once, but the order only on the next visit, so that nothing moves under the finger. The light behind the podium shows while the mouse is on the picture or the block. On phones it shows after a 点赞 on the podium, and goes out when the visitor taps elsewhere or scrolls, because grey text on it is hard to read. While the light shows, the heading and the rows take darker text colours.
- **Ranking row:** picture on the left with its rank in the corner; name, first tag and one "♡ N 点赞" button on the right. Everything except the button opens the page of the image. Two columns from about `744px`, one on narrower screens. The button below the rows says how many are left, such as 查看剩下 17 名. When all are shown, 跳转上方 goes back to the top and shows the first 23 again.
- **Empty states:** faded or scattered artwork on `#F2F2F7` with the message in the centre and one button, 去探索. Without an account, the profile shows 登录 and 注册账号 there. After signing out, a new password or 注销账号, the message says what happened.
- **Edit profile (编辑资料):** settings-style list in two groups. The first has 头像, 昵称 and 用户 ID, the second 修改密码, 换恢复码, 退出登录 and 注销账号. Each row except 用户 ID opens its own screen. On the profile, the photo opens its screen without the list. The visitor chooses an avatar from those of the archive, because there is no upload. The back gesture goes back one screen. A nickname that is typed but not saved is still there when the visitor returns to its screen, but a password is not. A new recovery code stays on the screen until the visitor presses 存好了. 注销账号 first says what gets lost, then asks again and wants the password. Dialog on desktop, bottom sheet on phone.
- **Waiting and problems:** until the first images arrive, the wall shows eight empty squares, but only after `200ms`. A new search or choice keeps the old images until the new ones arrive. When the archive can't be reached, the page says so and offers 再试一次. A like that didn't work goes back, and its button shows 没有成功 for a moment. A button that waits for an answer says what it is doing, such as 正在登录….
- **Reload and way back:** the 探索, 分类 and 排行 pages and the profile come back as the visitor left them. That includes the scroll position, the search, the chosen topic or collection and the full ranking. After the way back from an image, the focus is on that image again.

## Laws of UX

The archive pages follow the 30 laws from [lawsofux.com](https://lawsofux.com/). Check this table before you change a page.

| Law | What the pages do |
| --- | --- |
| Aesthetic-Usability Effect | All archive pages take their colours, text styles and icons from the same files. |
| Choice Overload | The 分类 page shows a few of its topics and collections at a time, and the visitor chooses one. |
| Chunking | The 分类 page has three titled parts. The ranking has a podium and rows. 编辑资料 has two groups. |
| Cognitive Bias | The number on a collection is the number of images behind it. The ranking says what it counts. |
| Cognitive Load | The profile shows the number of liked images once, in the heading. |
| Doherty Threshold | A like shows at once. A search starts `250ms` after the last letter. A button says when it is waiting. |
| Fitts's Law | Small buttons react in a larger area. In the ranking, the whole row opens the image. |
| Flow | The way back from an image leads to the same place on the page before. |
| Goal-Gradient Effect | 查看剩下 17 名 says how much of the ranking is left. |
| Hick's Law | An image offers two actions on the 探索 page and three on its own page. |
| Jakob's Law | Enter searches, the back gesture leaves an image or an editing screen, and 我的 is the last tab on phones. |
| Law of Common Region | On phones, one outline holds the four tabs at the bottom. |
| Law of Proximity | Each count is next to the name it belongs to, or right below it. |
| Law of Prägnanz | The filters are plain pills in straight rows. |
| Law of Similarity | An image opens the same page from everywhere. |
| Law of Uniform Connectedness | The heart sits on the image it belongs to. |
| Mental Model | 点赞记录 shows exactly the images that the visitor liked, also on another device. |
| Miller's Law | The bar on phones has four tabs, and the header on desktop has three links. |
| Occam's Razor | Every control on the archive pages works. What the library can't do yet has no button, so only the demo library shows comments. |
| Paradox of the Active User | No page needs an introduction. When a search finds nothing, the visitor can go on with a tag. |
| Pareto Principle | Saving the image, the main task, has the only filled button on the page of an image. |
| Parkinson's Law | The login page fills in the user ID that was used last. |
| Peak-End Rule | The gallery ends with a friendly line and a link to the ranking. |
| Postel's Law | Search and the login fields accept full-width letters. Search also finds `15`, `NW-000015` and 编号 15, and the login accepts 小蛙#12. |
| Selective Attention | Only the rows of 趋势 and the artwork behind an empty profile move by themselves. The rows stop for the mouse, a touch, the keyboard and a choice. |
| Serial Position Effect | 探索 is the first tab and 我的 the last. When a search finds nothing, the tags with the most images come first. |
| Tesler's Law | The page converts the image for the chat app and picks sharing or copying to suit the device. |
| Von Restorff Effect | 点赞 turns red when it is on. In the ranking, only first place is yellow. |
| Working Memory | The heading repeats the chosen topic or collection, and the address keeps it after a reload. |
| Zeigarnik Effect | A visitor who pressed 点赞 before signing in comes back to the same place, and the image is liked. An unsaved nickname is kept. |
