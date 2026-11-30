"use strict";

const radioReplay = (() => {
  const panel = document.getElementById("radio-replay");
  const slider = document.getElementById("radio-frame");
  const band = document.getElementById("radio-band");
  const play = document.getElementById("radio-play");
  const summary = document.getElementById("radio-summary");
  const plot = document.getElementById("spectrum");
  const waterfall = document.getElementById("waterfall");
  let data;
  let timer;
  let last = 0;

  function canvasSize(canvas) {
    const scale = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    canvas.width = width * scale;
    canvas.height = height * scale;
    const context = canvas.getContext("2d");
    context.scale(scale, scale);
    context.font = "11px ui-monospace, monospace";
    return { width, height, context };
  }

  function draw() {
    if (!data || panel.hidden) return;
    const index = Number(slider.value);
    const frame = data.frames[index];
    const middle = Math.floor(frame.bins.length / 2);
    const start = band.value === "high" ? middle : 0;
    const end = band.value === "low" ? middle : frame.bins.length;
    const bins = frame.bins.slice(start, end);
    const frequency = bin => (data.start_mhz + data.step_mhz * bin).toFixed(1);
    const bounds = `${frequency(start)}–${frequency(end - 1)} MHz`;
    const peak = Math.max(...bins);
    const timestamp = new Date(frame.ts * 1000).toLocaleTimeString();
    summary.textContent = `${timestamp} · ${bounds} · Peak ${peak} ${data.unit} at ${frequency(start + bins.indexOf(peak))} MHz`;
    plot.setAttribute("aria-label", "Synthetic spectrum. " + summary.textContent);
    waterfall.setAttribute("aria-label", `Synthetic waterfall for ${bounds}. ${index + 1} sequential frames ending at ${timestamp}.`);

    const { width, height, context } = canvasSize(plot);
    const left = 46;
    const right = width - 10;
    const top = 14;
    const bottom = height - 24;
    const y = power => bottom - (power + 100) * (bottom - top) / 60;
    for (const power of [-100, -80, -60, -40]) {
      context.strokeStyle = "#35403a";
      context.beginPath();
      context.moveTo(left, y(power));
      context.lineTo(right, y(power));
      context.stroke();
      context.fillStyle = "#adb9b1";
      context.fillText(power, 4, y(power) + 3);
    }
    context.fillText(frequency(start), left, height - 6);
    context.textAlign = "right";
    context.fillText(frequency(end - 1) + " MHz", right, height - 6);
    context.strokeStyle = "#bcef87";
    context.beginPath();
    bins.forEach((power, bin) => {
      const x = left + bin * (right - left) / (bins.length - 1);
      if (bin) context.lineTo(x, y(power));
      else context.moveTo(x, y(power));
    });
    context.stroke();

    const history = canvasSize(waterfall);
    const rowHeight = history.height / data.frames.length;
    const binWidth = history.width / bins.length;
    data.frames.slice(0, index + 1).reverse().forEach((sample, row) => {
      sample.bins.slice(start, end).forEach((power, col) => {
        const strength = Math.max(0, Math.min(1, (power + 95) / 50));
        history.context.fillStyle = `hsl(${200 - 125 * strength} 60% ${9 + 66 * strength}%)`;
        history.context.fillRect(col * binWidth, row * rowHeight, binWidth + 0.5, rowHeight + 0.5);
      });
    });
  }

  function pause() {
    clearInterval(timer);
    timer = undefined;
    play.textContent = "Play";
  }

  play.addEventListener("click", () => {
    if (timer) {
      pause();
      return;
    }
    if (Number(slider.value) === last) slider.value = 0;
    play.textContent = "Pause";
    timer = setInterval(() => {
      if (Number(slider.value) >= last || panel.hidden || document.hidden) {
        pause();
        return;
      }
      slider.value = Number(slider.value) + 1;
      draw();
    }, 550);
    draw();
  });
  slider.addEventListener("input", draw);
  band.addEventListener("change", draw);
  new ResizeObserver(draw).observe(panel);
  return {
    show(scenario, cutoff) {
      const lastFrame = scenario.frames.findLastIndex(frame => frame.ts <= cutoff);
      if (lastFrame < 0) {
        this.hide();
        return;
      }
      if (data !== scenario || last !== lastFrame) {
        data = scenario;
        last = lastFrame;
        slider.max = last;
        slider.value = last;
      }
      panel.hidden = false;
      draw();
    },
    hide() {
      panel.hidden = true;
      pause();
    },
  };
})();
