window.__ModuleLoader__.load({
  id: 'dsh-taskflow-local',
  factory: (require) => {
    const React = require('react'),
      h = React.createElement
    const id = 'taskflow-local'
    const lang = window.navigator?.language || 'zh'
    const label = (zh, en) => /^en(?:-|$)/i.test(lang) ? en : zh
    function Icon() {
      return h(
        'svg',
        {
          width: 19,
          height: 19,
          viewBox: '0 0 24 24',
          fill: 'none',
          stroke: 'currentColor',
          strokeWidth: 1.7,
        },
        h('rect', { x: 2, y: 3, width: 7, height: 7, rx: 2 }),
        h('rect', { x: 15, y: 14, width: 7, height: 7, rx: 2 }),
        h('path', { d: 'M5.5 10v6a2 2 0 0 0 2 2h7M9 6h7a2 2 0 0 1 2 2v6' }),
      )
    }
    function validPreview(value) {
      const url = new URL(value)
      if (
        url.protocol !== 'http:' ||
        url.hostname !== '127.0.0.1' ||
        !url.port ||
        url.username ||
        url.password ||
        url.origin === window.location.origin ||
        url.hash ||
        url.search ||
        !/^\/[A-Za-z0-9_-]{24}\/.+\.html$/i.test(url.pathname)
      )
        throw Error(label('预览地址无效', 'Invalid preview URL'))
      return url.href
    }
    function apply(ctx) {
      function Panel({ getTaskflowSession }) {
        const session = getTaskflowSession()
        const ref = React.useRef(null)
        const [notice, setNotice] = React.useState('')
        React.useEffect(() => {
          const controller = new AbortController()
          const current = () =>
            !controller.signal.aborted && ctx.sidebarRight.commandTarget(null)?.sessionId === session
          async function post(data) {
            const resp = await fetch('/taskflow-local/request', {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                'X-Taskflow': 'panel',
                ...(location.protocol === 'dsh-app:' ? { 'X-Taskflow-Desktop': 'app' } : {}),
              },
              body: JSON.stringify({ session, ...data }),
              signal: controller.signal,
            })
            if (!resp.ok) throw new Error(label('DSH 本机任务接口返回 ', 'DSH local task endpoint returned ') + resp.status)
            return resp.json()
          }
          // A pending preview is data, never a command to surface a browser.
          // Only the host-side button can open it. Recheck after any intervening poll.
          let pending = null
          let opening = false
          async function openPreview(item) {
            if (opening || !current() || pending !== item) return
            opening = true
            const { digest, run, revision, previewId } = item
            try {
              const latest = (await post({ query: { op: 'status', id: run } })).preview
              if (!current() || pending !== item || !latest ||
                  ['digest', 'run', 'revision', 'previewId', 'url'].some(k => latest[k] !== item[k])) return
              const target = ctx.sidebarRight.commandTarget(null)
              if (target?.sessionId !== session || !ctx.sidebarRight.isTargetCurrent(target)) return
              let state = 'unavailable'
              try {
                await ctx.sidebarRight.openTab('browser', { params: { url: validPreview(item.url) } })
                state = 'requested'
              } catch { /* Let the manager report unavailable instead of retrying automatically. */ }
              if (!current() || pending !== item) return
              pending = null
              setNotice(state === 'requested' ? label('已请求预览 · 交互尚未验证', 'Preview requested · interaction unverified') : label('浏览器不可用 · 未验证', 'Browser unavailable · unverified'))
              await post({ ack: { digest, run, revision, state, previewId } })
            } catch {
              if (current()) setNotice(label('预览状态未确认，请刷新', 'Preview status unknown. Refresh to check.'))
            } finally {
              opening = false
            }
          }
          async function event(e) {
            if (
              !ref.current ||
              e.source !== ref.current.contentWindow ||
              e.data?.method !== 'taskflow/request' ||
              e.data?.jsonrpc !== '2.0'
            )
              return
            const msg = { id: e.data.id, jsonrpc: '2.0' }
            try {
              if (!session || !current()) throw Error(label('对话已变更，请打开当前会话的任务拓扑', 'Chat changed. Open TaskFlow in the current chat.'))
              const { selectedScope, session: ignored, ...query } = e.data.params
              const { preview, ...result } = await post({ query })
              if (!current()) return
              msg.result = result
              if (query.op === 'status') {
                if (!preview) {
                  pending = null
                  setNotice('')
                } else if (preview.previewId !== pending?.previewId) {
                  pending = null
                  setNotice('')
                  validPreview(preview.url)
                  pending = preview
                  setNotice(h('button', { type: 'button', onClick: () => openPreview(preview) }, label('查看候选预览', 'Preview candidate')))
                }
              }
            } catch (err) {
              msg.error = { code: -32000, message: err.message }
            }
            if (!controller.signal.aborted && ref.current && e.source === ref.current.contentWindow)
              e.source.postMessage(msg, '*')
          }
          window.addEventListener('message', event)
          return () => {
            controller.abort()
            window.removeEventListener('message', event)
          }
        }, [session])
        if (!session) return h('p', null, label('等待 DSH 当前会话', 'Waiting for the current DSH session'))
        return h(
          'div',
          {
            key: session,
            style: { display: 'flex', flexDirection: 'column', height: '100%', width: '100%' },
          },
          notice && h('small', { role: 'status', style: { padding: 8 } }, notice),
          h('iframe', {
            ref,
            title: label('任务拓扑', 'TaskFlow'),
            src: '/taskflow-local/view',
            sandbox: 'allow-scripts allow-downloads',
            style: {
              display: 'block',
              height: '100%',
              width: '100%',
              minHeight: '350px',
              border: 0,
              flex: 1,
            },
          }),
        )
      }
      ctx.effect(
        () =>
          ctx.sidebarRightTabs.register({
            id,
            kind: id,
            title: () => label('任务拓扑', 'TaskFlow'),
            guide: [
              {
                id: 'taskflow',
                order: 18,
                title: () => label('任务拓扑', 'TaskFlow'),
                description: () => label('查看当前 DSH 会话的任务与交付', 'View tasks and deliverables for this DSH session'),
                icon: Icon,
              },
            ],
          }),
        'taskflow tab',
      )
      for (const [name, component] of [
        ['sidebar.right.pane.tab', Panel],
        ['sidebar.right.pane.tab.title', () => h('span', null, label('任务拓扑', 'TaskFlow'))],
      ]) {
        ctx.effect(
          () =>
            ctx.slots.inject(name, () =>
              ctx.slots.register(
                { name, key: id, inject: (sessionId) => ({ getTaskflowSession: () => sessionId }) },
                component,
              ),
            ),
          'taskflow: ' + name,
        )
      }
    }
    return { inject: ['slots', 'sidebarRight', 'sidebarRightTabs'], apply }
  },
})
