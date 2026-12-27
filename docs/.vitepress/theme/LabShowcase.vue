<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useData, withBase } from 'vitepress'

const { lang } = useData()
const en = computed(() => lang.value === 'en-US')
const selected = ref(0)
const motion = ref(false)
onMounted(() => {
  motion.value = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
})
const labs = computed(() => en.value ? [
  {
    name: 'SO-101', topic: 'Tracking', file: 'so101-belt-en',
    title: 'How does the arm pick up a block on a moving conveyor belt?',
    body: 'The dashed outline on the left shows where the red block started. By the time the gripper closes, the block has moved outside the outline. On the right, the arm adjusts its aim as the block moves and picks it up.',
    note: 'First 12 s · 2× · 8.2 s loop',
    link: '/simulation/so101/experiment-06.html', action: 'Try Lab 6 (Chinese)',
    alt: 'The left gripper closes on empty space. The right one catches the red block and stacks it on the green one.'
  }, {
    name: 'R1-7A', topic: 'Marker sorting', file: 'r17a-overview',
    title: 'How does the arm follow an instruction to put a marker away?',
    body: '“Put the blue marker into the case.” After receiving this instruction, the arm uses its wrist camera to scan the case and the table, and a vision module locates the empty slots and the two markers. The LLM then picks the blue marker and an open slot, and the arm lifts it, turns it upright, and drops it into the case.',
    note: 'Scan, decide, and place · 17 s loop',
    link: '/simulation/unitree-r17a/', action: 'Explore R1-7A labs (Chinese)',
    alt: 'The arm scans the case and table with its wrist camera, picks up the blue marker, turns it upright, and places it into an empty slot.'
  }
] : [
  {
    name: 'SO-101', topic: '动态抓取', file: 'so101-belt',
    title: '机械臂怎样抓住传送带上的积木？',
    body: '左图中的虚线框标出了红色积木最初的位置。等夹爪合拢时，积木已经移到了框外。右图中，机械臂根据积木的位置不断调整抓取点，顺利抓住了积木。',
    note: '前 12 秒 · 两倍速 · 每轮 8.2 秒',
    link: '/simulation/so101/experiment-06.html', action: '动手做实验 6 · 分层系统',
    alt: '左侧夹爪抓空，右侧夹爪将红色积木叠在绿色积木上'
  }, {
    name: 'R1-7A', topic: '整理马克笔', file: 'r17a-overview',
    title: '机器人怎样按指令把蓝笔收进笔盒？',
    body: '“把桌上的蓝笔收进笔盒。”收到这条指令后，机械臂先用腕部相机依次拍下笔盒和桌面，由视觉程序找出空位和桌上的两支笔。大模型根据指令选中蓝笔和一个空位，机械臂随即将蓝笔夹起、翻转，竖着放进笔盒。',
    note: '拍摄、决策到放入 · 每轮 17 秒',
    link: '/simulation/unitree-r17a/', action: '进入 R1-7A 系列实验',
    alt: '机械臂用腕部相机拍摄笔盒和桌面，夹起蓝笔翻转并竖着放进空位'
  }
])
const lab = computed(() => labs.value[selected.value])
const dimensions = computed(() => lab.value.name === 'R1-7A'
  ? { width: 664, height: 468 }
  : { width: 804, height: 374 })
const media = computed(() => withBase('/demos/' + lab.value.file + (motion.value ? '.gif' : '.png')))
</script>

<template>
  <section class="showcase" :aria-label="en ? 'Simulation demos' : '仿真实验对照'">
    <div class="top">
      <div class="switch" role="group" :aria-label="en ? 'Choose a lab' : '选择实验'">
        <button v-for="(item, i) of labs" :key="item.file" :aria-pressed="selected === i" @click="selected = i">
          <strong>{{ item.name }}</strong> {{ item.topic }}
        </button>
      </div>
      <span class="kind">{{ en ? 'Simulation replay · Program control' : '仿真回放 · 程序控制' }}</span>
    </div>
    <div class="comparison">
      <figure>
        <a :href="withBase(lab.link)" :aria-label="lab.action">
          <img :key="media" :src="media" :alt="lab.alt" v-bind="dimensions" />
        </a>
        <figcaption>
          <button class="toggle" @click="motion = !motion">
            <svg viewBox="0 0 16 16" width="15" height="15" fill="currentColor" aria-hidden="true">
              <path v-if="motion" d="M2 3h12v10H2zm1.5 1.5v7h9v-7z" fill-rule="evenodd"/>
              <path v-else d="M4 2l10 6-10 6z"/>
            </svg>
            {{ motion ? (en ? 'Show still image' : '查看静态图') : (en ? 'Play GIF' : '播放动图') }}
          </button>
          <span>{{ lab.note }}</span>
        </figcaption>
      </figure>
      <div class="copy" aria-live="polite">
        <h2>{{ lab.title }}</h2>
        <p>{{ lab.body }}</p>
        <a :href="withBase(lab.link)">{{ lab.action }} <span aria-hidden="true">→</span></a>
      </div>
    </div>
    <p v-if="selected === 0" class="foot">{{ en ? 'Annotations were added after each run. The final frame reports the independent score for the full trial.' : '图中的标记都是在回放时加上的。动图的最后一帧显示独立评分器对整个回合的判定结果。' }}</p>
    <p v-else class="foot">{{ en ? 'The top bar tracks each stage, and the final frame zooms in on the blue marker seated in the case.' : '上方进度条标出当前阶段，最后放大展示放进笔盒里的蓝笔。' }}</p>
  </section>
</template>

<style scoped>
.showcase {max-width:1152px; margin:0 auto 54px; width:calc(100% - 128px); color:var(--vp-c-text-1)}
.top,.switch,figcaption,.toggle {display:flex; align-items:center}
.top,figcaption {justify-content:space-between}
.top {border-bottom:1px solid var(--vp-c-divider);margin-bottom:24px;gap:12px}
.switch {gap:32px}
.switch button {padding:12px 1px; border-bottom:3px solid transparent; color:var(--vp-c-text-2);font-size:16px;transition:color .15s}
.switch strong {font-weight:680; margin-right:5px}
.switch button[aria-pressed=true],.switch button:hover {color:var(--vp-c-brand-1)}
.switch button[aria-pressed=true] {border-color:currentColor}
.kind,figcaption,.foot {font-size:13px;color:var(--vp-c-text-2);line-height:1.55}
.comparison {display:grid;grid-template-columns: 1.72fr 1fr;gap:5%;align-items:center}
figure {margin:0;min-width:0}
figure img {display:block;border-radius:10px;width:100%;height:auto;border:1px solid var(--vp-c-divider)}
figcaption {gap:8px; margin-top:12px;flex-wrap:wrap}
.toggle {gap:5px;color:var(--vp-c-brand-1);font-weight:600;min-height:32px}
.copy h2 {font-size:clamp(23px,2.1vw,30px); line-height:1.37;font-weight:680;letter-spacing:-.02em;text-wrap:balance}
.copy p {font-size:16px;color:var(--vp-c-text-2);line-height:1.8;margin:16px 0 21px}
.copy a {color:var(--vp-c-brand-1);font-weight:600;font-size:16px}
.copy a:hover,.toggle:hover {text-decoration:underline}
.copy a span {display:inline-block;margin-left:4px}
.foot {margin-top:5px}
@media (max-width:959px) {
  .showcase {width:calc(100% - 80px);margin-bottom:36px}
  .comparison {grid-template-columns:1fr;gap:14px}
  .copy {display:contents}
  .copy h2 {grid-row:1}
  .copy p,.foot {margin:0}
  .foot {margin-top:14px}
}
@media (max-width:660px) {
  .showcase {width:calc(100% - 40px)}
  .top {display:block;position:relative;margin:0 0 46px}
  .kind {position:absolute;top:calc(100% + 13px);left:0}
  .switch {justify-content:space-between;gap:8px}
  .switch button {font-size:14px}
  .switch strong {margin-right:1px}
  figcaption,.foot {font-size:12px}
  .copy h2 {font-size:21px}
  .copy p,.copy a {font-size:15px}
  figcaption {margin-top:6px}
}
</style>
