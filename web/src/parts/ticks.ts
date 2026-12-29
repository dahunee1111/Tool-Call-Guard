/** 그래프의 눈금. 결과가 아니라 배치다. 0부터 끝값까지, 끝값을 4칸 이하로 나누는 가장 작은 간격(1, 2, 5, 10, 20, 50 …)이다. */
export function ticksUpTo(end: number): number[] {
  if (!(end >= 1)) return [0];
  let step = 1;
  for (let unit = 1; end / step > 4; unit *= 10) step = [unit, 2 * unit, 5 * unit].find((candidate) => end / candidate <= 4) ?? step;
  return Array.from({ length: Math.floor(end / step) + 1 }, (_, i) => i * step);
}
