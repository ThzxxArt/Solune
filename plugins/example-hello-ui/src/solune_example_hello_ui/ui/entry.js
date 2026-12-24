// Solune example UI plugin — a plain ES module, no build step required.
// The host exposes the Vue runtime on window.Solune.vue and calls activate(ctx).

const QUOTES = [
  { text: '把光影与旋律，收进一个家。', from: 'Solune · 拾光' },
  { text: '山中何事？松花酿酒，春水煎茶。', from: '张可久' },
  { text: '人生如逆旅，我亦是行人。', from: '苏轼' },
  { text: '慢慢来，比较快。', from: '拾光手记' },
  { text: '万物皆有裂痕，那是光照进来的地方。', from: 'Leonard Cohen' },
  { text: '愿你的每一次播放，都像初见时心动。', from: '拾光手记' },
  { text: '海上生明月，天涯共此时。', from: '张九龄' },
  { text: '我们一路奋战，不是为了改变世界，而是为了不让世界改变我们。', from: '《熔炉》' },
]

const STYLE_ID = 'solune-plugin-hello-ui-style'
const CSS = `
.solune-hello { margin-top: 8px; }
.solune-hello__head { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.solune-hello__title { font-size: 20px; font-weight: 700; letter-spacing: .02em; margin: 0; color: var(--sol-text, #f4f5f8); }
.solune-hello__badge {
  font-size: 11px; padding: 3px 9px; border-radius: 999px; letter-spacing: .06em;
  color: var(--sol-gold, #f6b64b); background: rgba(246, 182, 75, .12); border: 1px solid rgba(246, 182, 75, .28);
}
.solune-hello__card {
  position: relative; overflow: hidden; padding: 26px 28px; border-radius: 22px;
  background: linear-gradient(135deg, rgba(246, 182, 75, .10), rgba(139, 108, 255, .10) 55%, rgba(91, 140, 255, .10));
  border: 1px solid rgba(255, 255, 255, .10);
  box-shadow: 0 20px 50px -28px rgba(0, 0, 0, .8);
}
.solune-hello__glow {
  position: absolute; width: 220px; height: 220px; right: -70px; top: -90px; border-radius: 50%;
  background: radial-gradient(circle, rgba(246, 182, 75, .35), transparent 70%); filter: blur(10px); pointer-events: none;
}
.solune-hello__quote {
  position: relative; margin: 0 0 16px; font-size: 22px; line-height: 1.6; font-weight: 600;
  color: var(--sol-text, #f4f5f8); letter-spacing: .02em;
}
.solune-hello__foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.solune-hello__from { font-size: 13px; color: var(--sol-text-2, rgba(244, 245, 248, .64)); }
.solune-hello__btn {
  appearance: none; cursor: pointer; font-size: 13px; padding: 7px 16px; border-radius: 999px;
  color: #0b0d16; font-weight: 600; border: 0;
  background: linear-gradient(135deg, #ffd27a, #f6b64b 45%, #8fb2ff);
  transition: transform .2s ease, box-shadow .2s ease;
}
.solune-hello__btn:hover { transform: translateY(-1px); box-shadow: 0 8px 22px -10px rgba(246, 182, 75, .8); }
@media (max-width: 640px) {
  .solune-hello__card { padding: 20px; }
  .solune-hello__quote { font-size: 18px; }
}
`

export default {
  activate(ctx) {
    const vue = (window.Solune && window.Solune.vue) || null
    if (!vue || !vue.h) {
      console.warn('[example.hello-ui] Solune host runtime not found; plugin skipped')
      return
    }
    const { h, ref, computed } = vue
    if (!document.getElementById(STYLE_ID)) {
      const style = document.createElement('style')
      style.id = STYLE_ID
      style.textContent = CSS
      document.head.appendChild(style)
    }
    const DailyQuote = {
      name: 'SoluneDailyQuote',
      setup() {
        // Deterministic quote per local calendar day, with a button to cycle through the rest.
        const now = new Date()
        const dayNumber = Math.floor(
          Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000
        )
        const offset = dayNumber % QUOTES.length
        const step = ref(0)
        const quote = computed(() => QUOTES[(offset + step.value) % QUOTES.length])
        return () =>
          h('section', { class: 'solune-hello' }, [
            h('div', { class: 'solune-hello__head' }, [
              h('h2', { class: 'solune-hello__title' }, '每日拾光'),
              h('span', { class: 'solune-hello__badge' }, '首页插件'),
            ]),
            h('div', { class: 'solune-hello__card' }, [
              h('div', { class: 'solune-hello__glow' }),
              h('p', { class: 'solune-hello__quote' }, '\u201c' + quote.value.text + '\u201d'),
              h('div', { class: 'solune-hello__foot' }, [
                h('span', { class: 'solune-hello__from' }, '\u2014\u2014 ' + quote.value.from),
                h(
                  'button',
                  {
                    class: 'solune-hello__btn',
                    type: 'button',
                    onClick: () => {
                      step.value += 1
                    },
                  },
                  '换一句',
                ),
              ]),
            ]),
          ])
      },
    }
    ctx.registerSlot('home.sections', { id: 'daily-quote', order: 90, component: DailyQuote })
  },
}
