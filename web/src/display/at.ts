/**
 * 응답 안의 한 자리: 값과, 그 값이 있는 곳(JSON 포인터)을 함께 들고 다닌다.
 * 화면은 값을 늘 이것으로 꺼내므로, 그린 글자에 적는 자리와 실제로 읽은 자리가 어긋날 수 없다.
 */
export class At<T> {
  readonly value: T;
  readonly path: string;

  constructor(value: T, path = "") {
    this.value = value;
    this.path = path;
  }

  get<K extends keyof T & string>(key: K): At<Exclude<T[K], undefined>> {
    const value = this.value[key];
    const path = `${this.path}/${key.replaceAll("~", "~0").replaceAll("/", "~1")}`;
    if (value === undefined) throw new Error(`응답에 없는 자리다: ${path}`);
    return new At(value as Exclude<T[K], undefined>, path);
  }

  /** 비어 있을 수 있는 자리. 비어 있으면 null이다. */
  some(): At<NonNullable<T>> | null {
    return this.value == null ? null : new At(this.value, this.path);
  }

  items<U>(this: At<U[]>): At<U>[] {
    return this.value.map((item, i) => new At(item, `${this.path}/${String(i)}`));
  }

  /** 하나뿐이거나 순서가 정해진 자리. 없으면 던진다. */
  item<U>(this: At<U[]>, index: number): At<U> {
    const found = this.items()[index];
    if (found === undefined) throw new Error(`응답에 없는 자리다: ${this.path}/${String(index)}`);
    return found;
  }

  /** 조건에 맞는 첫 항목. 없으면 던진다. */
  find<U>(this: At<U[]>, what: string, matches: (item: U) => boolean): At<U> {
    const found = this.items().find(({ value }) => matches(value));
    if (found === undefined) throw new Error(`${this.path}에 ${what}이(가) 없다`);
    return found;
  }
}
