// 在 Node 里打开一个页面，运行 src/ 里的 hook。React 是真的，但是不画东西，所以测不到组件画出来的样子
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

/** 打开一个新的页面，它什么都还不记得。t 是正在运行的测试，结束时关掉页面 */
export async function openPage(t, mode = 'development') {
  // React 更新页面时，会看焦点是不是在 iframe 里
  globalThis.window = Object.assign(new EventTarget(), { HTMLIFrameElement: class {} })
  const root = createRoot({ nodeType: 1, tagName: 'DIV', ownerDocument: null, addEventListener() {} })
  const vite = await createServer({
    root: import.meta.dirname + '/..',
    // 不读 vite.config.ts，也不准备依赖，不然会改掉 bun run dev 正在用的 node_modules/.vite
    configFile: false,
    mode,
    optimizeDeps: { noDiscovery: true },
    server: { middlewareMode: true, ws: false, watch: null },
  })
  t.after(async () => {
    await act(() => root.unmount())
    await vite.close()
  })

  return {
    load: (path) => vite.ssrLoadModule('/src/' + path),
    /** 在页面上用一个 hook。返回的函数给出它现在的结果 */
    async show(useHook) {
      let result
      const Shown = () => {
        result = useHook()
        return null
      }
      await act(() => root.render(createElement(MemoryRouter, null, createElement(Shown))))
      return () => result
    },
  }
}
