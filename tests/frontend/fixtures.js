// Synthetic histories. No recordings, device identifiers or wall-clock dependencies.
function cycle(start, mode, durations, ml, wh) {
  let time = start;
  const steps = durations.map((duration, progress) => {
    const step = {time, progress, power: 2};
    time += duration;
    return step;
  });
  return {start, end: time, mode, steps, ml, wh, partial: false, uncertain: false};
}
const rows = [
  {...cycle(1797000000, 1, [2793, 1666, 1838], 18000, 1310), minutes: 99, extra: 3},
  cycle(1796800000, 1, [3600, 2400, 3140], 21600, 1370),
  cycle(1796600000, 4, [900, 1356], 10800, 520),
];
const legacy = {recent: [rows[2]], total: {ml:10800, wh:520}, monthly: {ml:10800, wh:520}};
legacy.recent[0].steps[1].hint = '漂洗中';
const incomplete = {total:{}, monthly:{}, recent:[
  {mode: 4, end: 1796500300, steps:[{time:1796500000, temperature_raw:652}]}
]};
module.exports = {rows, legacy, incomplete};
