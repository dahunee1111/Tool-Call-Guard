/** 구간 그림의 축 (%p). 배치에 쓰는 값이고 결과가 아니다. 모든 구간이 이 안에 있는지는 테스트가 본다. */
export const AXIS = { from: -10, to: 12, ticks: [-10, -5, 0, 5, 10] };

/** 응답의 차이(0.013)가 축의 어디에 놓이는지. 왼쪽 끝이 0, 오른쪽 끝이 1이다. */
export const place = (value: number) => (value * 100 - AXIS.from) / (AXIS.to - AXIS.from);
