---
name: "Naiwa Archive Design System"
description: "Minimalist monochrome light theme (#FFFFFF page, #F2F2F7 subelements, #1D1D1F ink) with a single yellow (#F5C518) highlight color for 奶蛙档案馆."
---

## Overview

奶蛙档案馆 (NAIWA ARCHIVE) is a crisp, restrained visual archive celebrating cute milk frog ("奶蛙") illustrations, classic memes, and artistic variations. The aesthetic pairs **Gallery Minimalism** with **Archival Catalog** clarity: a clean `#FFFFFF` canvas and pure monochrome `#1D1D1F` ink keep the UI quiet so colorful frog artwork stands out, with **Yellow (`#F5C518`)** for featured states and image actions, and **Red (`#BA1A1A`)** for the heart of a liked image.

Every screen is one responsive page. Below `768px` it switches to the phone layout. The desktop layout is designed at `1280px` and the phone layout at `390px`. The system prioritizes generous breathing room, crisp typographic hierarchy, and clean image-first cards with minimal metadata.

## Colors

The palette is intentionally restrained: white page, `#F2F2F7` subelements, `#1D1D1F` ink, `#6A6A6F` secondary text, and **Yellow (`#F5C518`)** as the highlight.

- **Primary:** Monochrome ink (`#1D1D1F`) for active filter pills, primary actions, and selected navigation states.
- **Secondary (Highlight):** Vibrant yellow (`#F5C518`) paired with dark ink (`#1D1D1F`) for first place and the actions shown on a selected image. The heart of a liked image turns red (`#BA1A1A`).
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

Motion is snappy and tactile: tapping a like heart responds immediately (`120ms`), while filter chip switches and drawer transitions settle smoothly (`220ms`). On phones, the image detail rises from the bottom edge in `360ms`. The tint over an image on the 探索 page spreads in `500ms`. The two rows of 趋势 move past all their topics in `120s` and `160s` on desktop, and in `220s` and `295s` on phones. Only `transform`, `opacity`, and `color` animate. The landing page also animates the size of its tick marks, arrow and tour steps. The login page also animates the place and size of its nine 奶蛙 and the height of an error message.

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
- **Terminology:** Always use **奶蛙** (for entries), **档案馆** (for the archive), **收录** (for cataloged items), and **点赞** (for likes). A liked image also stays in 我的, so there is no 收藏.
- **Numbers:** All like counts and catalog numbers use `tabular-nums` so counts align cleanly across cards.
- **Empty & interactive states:** Clear feedback when toggling likes or switching filters.

## Components

- **Button:** outline only, no fill: `1px #C7C7CC` border, pill shape, at least `110px` wide, `38px` high on desktop and `44px` on phone. The one filled button is 保存原图 in the image detail, so that the main task there stands out.
- **Quick double press:** if the first press changes what is under the finger, a second press within half a second does not count. So two quick presses on an image open it and never press 点赞 by accident. After half a second, a press on 点赞 counts. On the 探索 page, a quick press on the next image shows the actions of that image.
- **Liked images (点赞记录):** the profile shows them under one heading with their number, the newest like first.
- **Landing page (首页):** floating 奶蛙 pictures around the title, a turning ring with ten pictures per category, a video tour in seven steps, and a closing line-up. The category section fills the screen and stays in place while the visitor scrolls. Each scroll, swipe or arrow key moves to the next name, and after the last name the page moves on to the tour. While the visitor keeps scrolling without a pause, the name changes every `500ms`. A click on a picture in the ring enlarges it, and the next click or scroll closes it. On the keyboard, Tab or the left and right arrow keys choose a picture, Enter enlarges it, and Escape closes it. In the tour, the left and right arrow keys go one step back or forward. The last name, 查看分类, shows a sign-in card with a 登录 button. The closing heading, button and line-up fit on one screen. On desktop, the header stays at the top. It has the logo, 分类 / 导览 / 合影 for the parts of the page, and 进入档案馆, which opens the login page. On phones there is no header, and 进入档案馆 stays at the bottom of the screen except during the tour.
- **Login page (登录) and sign-up page (注册):** nine 奶蛙 stand around a form or a closing message. The login page also has the 找回密码 form. The eyes of the nine follow the pointer and the text cursor. They shut their eyes in the password field, and one of them peeks when the password is shown. When a field is wrong, they shake their heads, and the field gets a `2px` red outline with a message below it. Fields and buttons are `48px` high on desktop and `52px` on phone. On phones, the button of the closing message sits at the bottom of the screen.
- **Header, desktop:** logo, 探索 / 分类 / 排行, search, account button. The account button shows the visitor's avatar and name on every page.
- **Header, phone:** only the search box. Navigation is the bar at the bottom with 探索, 分类, 排行 and 我的. The icon of 我的 is the visitor's avatar. On phones and on desktop, a press on the link of the open page goes to its top.
- **Visitor:** on a first visit, the visitor is 新收藏家 with a plain avatar, and nothing is liked. The browser keeps the likes and the profile. Images that a visitor saved while 收藏 still existed count as liked. Signing up adds the nickname and keeps everything else. Signing in opens the sample account 奶蛙君.
- **Search:** `#F2F2F7` pill. While the visitor types, its border is ink and its background white. On the 探索 page and the profile, the images change with every letter. With pinyin, they change when the visitor has chosen the characters. The profile searches the liked images. On the 分类 and 排行 pages, Enter opens the 探索 page with the result. A code works in any usual spelling, such as `15`, `NW-000015` or 编号 15. Words that fit every image, such as 奶蛙 and 表情包, make no difference. When a Chinese word finds nothing, the 探索 page drops its last character until something fits, and says so. So 圣诞节 finds the image for 圣诞. If nothing is found at all, the page offers something to press.
- **Image mark:** on the 探索 and 分类 pages, a liked image has a red heart on a white circle of `24px` in its top right corner.
- **Image actions:** on the 探索 page, the first tap on an image tints it and shows 点赞 and 详细. The page scrolls until both are clear of the bar at the bottom. A second tap on the tint opens the image detail. The buttons look `32px` high on desktop and `36px` on phone. On the other pages, the first tap opens the image detail.
- **Image detail (详细):** dialog on desktop, bottom sheet on phone. On desktop, the image can be as high as the window minus `300px`, so that 保存原图 stays in view. On phones it is at most `320px` high. A small file is not enlarged. 点赞 and 分享 are in one row below the image, with 保存原图 under them. On desktop, 复制图片 takes the place of 分享. 保存原图 answers with 正在保存…. The tag and the series open the 分类 page with that choice. The close button, a tap outside and a pull on the top of the sheet close it. The back gesture and Escape go back one step, to the page or to the image before.
- **Topics (趋势):** 18 pills in two rows, `58px` high, each with a small round image and a name. The rows move by themselves in opposite directions and fade out at both ends. A row stops while the mouse is on it. After a touch, a sideways scroll or the Tab key, it stays where it is, and the visitor moves it. Both rows stop while a topic or a collection is chosen. The chosen pill is ink with white text. 全部图片 shows every image. `TREND_ROWS` in [pictures.ts](./src/data/pictures.ts) lists the images of each topic, and the first one is the round image.
- **Collections (分类合集):** five cards in one strip, each with three of its images, its name and its count. On desktop, the arrows move the strip by one card, and from either end they lead to the other. The strip fades out on the right, where more cards follow. When all five fit, from `2064px`, the arrows and the fade are gone. On phones, the visitor swipes. The chosen card has a `2px` ink ring.
- **One choice at a time:** a topic replaces a collection, and a collection replaces a topic. The heading above the images names the choice and counts its images. A second press on the choice brings all images back, and so do 全部图片 and 看全部图片. Two quick presses count as one. When a visitor comes with a choice, through an address, a link or the way back, the row moves until the choice is in view.
- **Podium:** three coloured blocks with the picture on top, the name, the rank in Anton, then the like button. No leading zeros. The picture, the name and the block open the image detail. Next to the heading, 按总点赞数排名 says how the images are ranked. The light behind the podium shows while the mouse is on the picture or the block. On phones it shows after a 点赞 on the podium, and goes out when the visitor taps elsewhere or scrolls, because grey text on it is hard to read.
- **Ranking row:** picture on the left with its rank in the corner; title, tag and one "♡ N 点赞" button on the right. Everything except the button opens the image detail. Two columns from about `744px`, one on narrower screens. The button below the rows says how many are left, such as 查看剩下 19 名.
- **Empty states:** faded or scattered artwork on `#F2F2F7` with the message in the centre and one button, 去探索.
- **Edit profile (编辑资料):** settings-style list of 头像, 昵称, 用户名 and 简介. Each row opens its own editing screen. On the profile, the photo and a missing bio open theirs without the list. The back gesture goes back one screen. Text that is typed but not saved is still there when the visitor returns to its screen. Dialog on desktop, bottom sheet on phone.
- **Reload and way back:** the 探索, 分类 and 排行 pages and the profile come back as the visitor left them. That includes the scroll position, the search on the 探索 page, the chosen topic or collection, the full ranking and the open image.

## Laws of UX

The archive pages follow the 30 laws from [lawsofux.com](https://lawsofux.com/). Check this table before you change a page.

| Law | What the pages do |
| --- | --- |
| Aesthetic-Usability Effect | All archive pages take their colours, text styles and icons from the same files. |
| Choice Overload | The 分类 page shows a few of its 18 topics and 5 collections at a time, and the visitor chooses one. |
| Chunking | The 分类 page has three titled parts. The ranking has a podium and rows. |
| Cognitive Bias | The number on a collection is the number of images behind it. The ranking says what it counts. |
| Cognitive Load | The profile shows the number of liked images once, in the heading. |
| Doherty Threshold | Search results follow each letter within `400ms`, also on a slow phone. Images keep their place while they load. |
| Fitts's Law | Small buttons react in a larger area. In the ranking, the whole row opens the image. |
| Flow | The image detail opens over the page, and closing it returns to the same place. |
| Goal-Gradient Effect | 查看剩下 19 名 says how much of the ranking is left. |
| Hick's Law | An image offers two actions on the 探索 page and three when it is open. |
| Jakob's Law | Enter searches, the back gesture closes an image or an editing screen, and 我的 is the last tab on phones. |
| Law of Common Region | On phones, one outline holds the four tabs at the bottom. |
| Law of Proximity | Each count is next to the name it belongs to, or right below it. |
| Law of Prägnanz | The filters are plain pills in straight rows. |
| Law of Similarity | An image opens the same detail on all four pages. |
| Law of Uniform Connectedness | The heart sits on the image it belongs to. |
| Mental Model | The profile shows exactly the images that the visitor liked. On a first visit, there are none. |
| Miller's Law | The bar on phones has four tabs, the header on desktop has three links, and there are five collections. |
| Occam's Razor | Every control on the archive pages works. One mark, 点赞, also keeps the image. |
| Paradox of the Active User | No page needs an introduction. When a search finds nothing, the visitor can go on with a tag. |
| Pareto Principle | Saving the image, the main task, has the only filled button. |
| Parkinson's Law | A missing bio opens its text field directly. |
| Peak-End Rule | The gallery ends with a friendly line and a link to the ranking. |
| Postel's Law | Search and the login fields accept full-width letters. Search also finds `15`, `NW-000015` and 编号 15, and the login fields accept `+86`. |
| Selective Attention | Only the rows of 趋势 and the artwork behind an empty profile move by themselves. The rows stop for the mouse, a touch, the keyboard and a choice. |
| Serial Position Effect | 探索 is the first tab and 我的 the last. When a search finds nothing, the tags with the most images come first. |
| Tesler's Law | The page converts the image for the chat app and picks sharing or copying to suit the device. |
| Von Restorff Effect | On an image, 点赞 is yellow, and it turns red when it is on. |
| Working Memory | The heading repeats the chosen topic or collection, and the address keeps it after a reload. |
| Zeigarnik Effect | An empty profile shows what is missing and lets the visitor add it there. Unsaved text in the profile editor is kept. |
