<template>
  <div class="aurora-bg" aria-hidden="true">
    <div class="blob blob-gold"></div>
    <div class="blob blob-violet"></div>
    <div class="blob blob-blue"></div>
    <div class="grain"></div>
  </div>
</template>

<style scoped>
.aurora-bg {
  position: fixed;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  pointer-events: none;
  background: radial-gradient(120% 90% at 50% 0%, #0e1326 0%, #070810 56%, #05060c 100%);
}
.blob {
  position: absolute;
  border-radius: 50%;
  filter: blur(110px);
  opacity: 0.32;
  will-change: transform;
}
.blob-gold {
  width: 46vw;
  height: 46vw;
  left: -12vw;
  top: -20vw;
  background: radial-gradient(circle, #f6b64b 0%, rgba(240, 138, 75, 0.35) 45%, transparent 70%);
  animation: sol-drift 28s ease-in-out infinite;
}
.blob-violet {
  width: 40vw;
  height: 40vw;
  right: -10vw;
  top: 14vh;
  background: radial-gradient(circle, #8b6cff 0%, rgba(200, 109, 215, 0.3) 45%, transparent 70%);
  animation: sol-drift 34s ease-in-out infinite reverse;
}
.blob-blue {
  width: 54vw;
  height: 54vw;
  left: 22vw;
  bottom: -36vw;
  background: radial-gradient(circle, #5b8cff 0%, rgba(91, 140, 255, 0.22) 45%, transparent 70%);
  animation: sol-drift 40s ease-in-out infinite;
}
.grain {
  position: absolute;
  inset: 0;
  opacity: 0.05;
  background-image: radial-gradient(rgba(255, 255, 255, 0.65) 0.6px, transparent 0.8px);
  background-size: 3px 3px;
  mix-blend-mode: overlay;
}
@media (max-width: 768px) {
  .blob {
    filter: blur(72px);
    opacity: 0.26;
  }
}
</style>
