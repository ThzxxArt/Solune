import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import {
  Loader2,
  Pause,
  Play,
  Repeat,
  Repeat1,
  Volume2,
  VolumeX,
} from 'lucide-vue-next'
import MusicBar from '@/components/MusicBar.vue'
import { usePlayerStore, type Track } from '@/stores/player'
import { freshPinia } from '../helpers'

let pinia: ReturnType<typeof freshPinia>

const track1: Track = {
  id: 't1',
  title: '第一首',
  artist: '歌手A',
  album: '专辑A',
  durationMs: 120_000,
}
const track2: Track = { id: 't2', title: '第二首', durationMs: 185_000 }

beforeEach(() => {
  pinia = freshPinia()
})

function setupPlayer() {
  const player = usePlayerStore(pinia)
  player.queue = [track1, track2]
  player.index = 0
  player.currentTime = 65
  player.duration = 300
  player.volume = 0.5
  const spies = {
    init: vi.spyOn(player, 'init').mockImplementation(() => {}),
    seekRatio: vi.spyOn(player, 'seekRatio').mockImplementation(() => {}),
    setVolume: vi.spyOn(player, 'setVolume').mockImplementation(() => {}),
    toggle: vi.spyOn(player, 'toggle').mockImplementation(() => {}),
    prev: vi.spyOn(player, 'prev').mockResolvedValue(undefined),
    next: vi.spyOn(player, 'next').mockResolvedValue(undefined),
    toggleShuffle: vi.spyOn(player, 'toggleShuffle').mockImplementation(() => {}),
    cycleRepeat: vi.spyOn(player, 'cycleRepeat').mockImplementation(() => {}),
    toggleMute: vi.spyOn(player, 'toggleMute').mockImplementation(() => {}),
    close: vi.spyOn(player, 'close').mockResolvedValue(undefined),
    playQueue: vi.spyOn(player, 'playQueue').mockResolvedValue(undefined),
  }
  return { player, spies }
}

function mountBar() {
  return mount(MusicBar, {
    global: { plugins: [pinia], stubs: { teleport: true } },
  })
}

describe('MusicBar', () => {
  it('renders nothing without a current track and appears once a track is set', async () => {
    const player = usePlayerStore(pinia)
    const initSpy = vi.spyOn(player, 'init').mockImplementation(() => {})
    const wrapper = mountBar()
    expect(wrapper.find('.mbar').exists()).toBe(false)
    expect(initSpy).toHaveBeenCalled()

    player.queue = [track1]
    player.index = 0
    player.currentTime = 65
    player.duration = 300
    await nextTick()
    expect(wrapper.find('.mbar').exists()).toBe(true)
    expect(wrapper.find('.mbar__text strong').text()).toBe('第一首')
    expect(wrapper.find('.mbar__text span').text()).toContain('歌手A · 专辑A')
    expect(wrapper.find('.mbar__cover span').text()).toBe('专')
  })

  it('falls back to unknown artist and title/拾 glyph', async () => {
    const player = usePlayerStore(pinia)
    vi.spyOn(player, 'init').mockImplementation(() => {})
    player.queue = [{ id: 'x', title: '', durationMs: 0 }]
    player.index = 0
    player.currentTime = 5
    player.duration = 0
    const wrapper = mountBar()
    expect(wrapper.find('.mbar__text span').text()).toBe('未知歌手')
    expect(wrapper.find('.mbar__cover span').text()).toBe('拾')
    expect(wrapper.find('.time').text()).toBe('0:05')
    expect(wrapper.findAll('.time')[1].text()).toBe('0:00')
  })

  it('renders play/loading/playback icon states and repeat/shuffle/mute variants', async () => {
    const { player } = setupPlayer()
    const wrapper = mountBar()

    // idle
    expect(wrapper.find('.mbar__play').attributes('aria-label')).toBe('播放')
    expect(wrapper.findComponent(Play).exists()).toBe(true)
    expect(wrapper.findComponent(Pause).exists()).toBe(false)

    // loading
    player.loading = true
    await nextTick()
    expect(wrapper.findComponent(Loader2).exists()).toBe(true)
    expect(wrapper.find('.mbar__play .spin').exists()).toBe(true)

    // playing
    player.loading = false
    player.playing = true
    await nextTick()
    expect(wrapper.find('.mbar__play').attributes('aria-label')).toBe('暂停')
    expect(wrapper.findComponent(Pause).exists()).toBe(true)

    // repeat variants
    player.repeat = 'one'
    await nextTick()
    expect(wrapper.find('.mbar__controls button[title="单曲循环"]').exists()).toBe(true)
    expect(wrapper.findComponent(Repeat1).exists()).toBe(true)
    const repeatBtn = wrapper.find('.mbar__controls .mbar__btn')
    expect(repeatBtn.classes()).toContain('on')

    player.repeat = 'all'
    await nextTick()
    expect(wrapper.find('.mbar__controls button[title="列表循环"]').exists()).toBe(true)
    expect(wrapper.findComponent(Repeat).exists()).toBe(true)

    player.repeat = 'off'
    await nextTick()
    const offBtn = wrapper.find('.mbar__controls button[title="顺序播放"]')
    expect(offBtn.exists()).toBe(true)
    expect(offBtn.classes()).not.toContain('on')

    // shuffle state
    player.shuffle = true
    await nextTick()
    expect(wrapper.find('.mbar__controls button[aria-label="随机播放"]').classes()).toContain('on')

    // mute state
    player.muted = true
    await nextTick()
    expect(wrapper.find('.mbar__side button[aria-label="取消静音"]').exists()).toBe(true)
    expect(wrapper.findComponent(VolumeX).exists()).toBe(true)
    player.muted = false
    await nextTick()
    expect(wrapper.find('.mbar__side button[aria-label="静音"]').exists()).toBe(true)
    expect(wrapper.findComponent(Volume2).exists()).toBe(true)

    // slider values
    const progressInput = wrapper.find('.mbar__progress input')
    expect((progressInput.element as HTMLInputElement).value).toBe('217')
    const volumeInput = wrapper.find('.mbar__vol')
    expect((volumeInput.element as HTMLInputElement).value).toBe('50')
  })

  it('wires bar controls, seek/volume inputs and cover click', async () => {
    const { player, spies } = setupPlayer()
    const wrapper = mountBar()

    await wrapper.find('.mbar__cover').trigger('click')
    expect(player.expanded).toBe(true)

    await wrapper.find('.mbar__play').trigger('click')
    expect(spies.toggle).toHaveBeenCalledTimes(1)
    await wrapper.find('.mbar__controls button[aria-label="上一首"]').trigger('click')
    expect(spies.prev).toHaveBeenCalledTimes(1)
    await wrapper.find('.mbar__controls button[aria-label="下一首"]').trigger('click')
    expect(spies.next).toHaveBeenCalledTimes(1)
    await wrapper.find('.mbar__controls button[aria-label="列表循环"]').trigger('click')
    expect(spies.cycleRepeat).toHaveBeenCalledTimes(1)
    await wrapper.find('.mbar__controls button[aria-label="随机播放"]').trigger('click')
    expect(spies.toggleShuffle).toHaveBeenCalledTimes(1)
    await wrapper.find('.mbar__side button[aria-label="静音"]').trigger('click')
    expect(spies.toggleMute).toHaveBeenCalledTimes(1)

    await wrapper.find('.mbar__progress input').setValue('500')
    expect(spies.seekRatio).toHaveBeenCalledWith(0.5)
    await wrapper.find('.mbar__vol').setValue('40')
    expect(spies.setVolume).toHaveBeenCalledWith(0.4)

    await wrapper.find('.mbar__side button[title="播放队列"]').trigger('click')
    expect(player.expanded).toBe(true)
    await wrapper.find('.mbar__side button[aria-label="关闭播放器"]').trigger('click')
    expect(spies.close).toHaveBeenCalledTimes(1)
  })

  it('renders the expanded now-playing overlay with queue and controls', async () => {
    const { player, spies } = setupPlayer()
    player.expanded = true
    player.playing = true
    const wrapper = mountBar()

    expect(wrapper.find('.np').exists()).toBe(true)
    expect(wrapper.find('.np__info h2').text()).toBe('第一首')
    expect(wrapper.find('.np__info p').text()).toBe('歌手A · 专辑A')
    expect(wrapper.find('.np__art-glyph').text()).toBe('专')
    expect(wrapper.find('.np__disc').classes()).toContain('spinning')
    const items = wrapper.findAll('.np__qitem')
    expect(items).toHaveLength(2)
    expect(items[0].classes()).toContain('active')
    expect(items[0].find('.np__eq').exists()).toBe(true)
    expect(items[1].find('.np__qtext strong').text()).toBe('第二首')
    expect(items[1].find('.np__qtext small').text()).toBe('未知歌手')
    expect(items[0].find('.np__qdur').text()).toBe('2:00')
    expect(items[1].find('.np__qdur').text()).toBe('3:05')

    // inactive current shows index number instead of equalizer
    player.playing = false
    player.loading = true
    await nextTick()
    expect(wrapper.find('.np__eq').exists()).toBe(false)
    expect(wrapper.find('.np__qindex').text()).toBe('1')
    expect(wrapper.find('.np__play .spin').exists()).toBe(true)
    expect(wrapper.find('.np__disc').classes()).not.toContain('spinning')

    // overlay controls
    await wrapper.find('.np__controls button[aria-label="随机播放"]').trigger('click')
    expect(spies.toggleShuffle).toHaveBeenCalled()
    await wrapper.find('.np__controls button[aria-label="上一首"]').trigger('click')
    expect(spies.prev).toHaveBeenCalled()
    await wrapper.find('.np__play').trigger('click')
    expect(spies.toggle).toHaveBeenCalled()
    await wrapper.find('.np__controls button[aria-label="下一首"]').trigger('click')
    expect(spies.next).toHaveBeenCalled()
    await wrapper.find('.np__controls button[aria-label="列表循环"]').trigger('click')
    expect(spies.cycleRepeat).toHaveBeenCalled()
    await wrapper.find('.np__progress input').setValue('250')
    expect(spies.seekRatio).toHaveBeenCalledWith(0.25)

    // queue item click plays that index
    await items[1].trigger('click')
    expect(spies.playQueue).toHaveBeenCalledWith(player.queue, 1)

    // collapse and close
    await wrapper.find('.np__top button[aria-label="收起"]').trigger('click')
    expect(player.expanded).toBe(false)
    await nextTick()
    expect(wrapper.find('.np').exists()).toBe(false)

    player.expanded = true
    await nextTick()
    await wrapper.find('.np__top button[aria-label="关闭播放器"]').trigger('click')
    expect(spies.close).toHaveBeenCalled()
  })

  it('closes the expanded now-playing overlay with Escape', async () => {
    const { player } = setupPlayer()
    player.expanded = true
    const wrapper = mountBar()
    expect(wrapper.find('.np').exists()).toBe(true)
    const event = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    window.dispatchEvent(event)
    await nextTick()
    expect(event.defaultPrevented).toBe(true)
    expect(player.expanded).toBe(false)
    expect(wrapper.find('.np').exists()).toBe(false)
  })

  it('hides the overlay when there is no track but expanded', () => {
    const player = usePlayerStore(pinia)
    vi.spyOn(player, 'init').mockImplementation(() => {})
    player.expanded = true
    const wrapper = mountBar()
    expect(wrapper.find('.mbar').exists()).toBe(false)
    expect(wrapper.find('.np').exists()).toBe(false)
  })

  it('shows repeat-one icon and labels inside the overlay for repeat one/off', async () => {
    const { player } = setupPlayer()
    player.expanded = true
    player.repeat = 'one'
    const wrapper = mountBar()
    expect(wrapper.find('.np__controls button[aria-label="单曲循环"]').exists()).toBe(true)
    expect(wrapper.find('.np__controls .np__ctrl.on').exists()).toBe(true)
    const queueActive = wrapper.findAll('.np__qitem')[0]
    expect(queueActive.find('.np__eq').exists()).toBe(false)
    player.repeat = 'off'
    await nextTick()
    expect(wrapper.find('.np__controls button[aria-label="顺序播放"]').classes()).not.toContain('on')
  })
})
