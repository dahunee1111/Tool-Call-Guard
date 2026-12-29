/** 운영 키와 승인자 이름. 이 탭의 메모리에만 있다. 주소, 브라우저 저장소, 콘솔에 쓰지 않는다 (질문 7). 새로 고치면 사라진다. */
export interface Identity {
  readonly key: string;
  readonly by: string;
}

/** 화면을 떠났다가 돌아와도 남도록 화면 밖에 둔다. */
export class Session {
  #identity: Identity = { key: "", by: "" };
  readonly #listeners = new Set<() => void>();

  readonly read = (): Identity => this.#identity;

  readonly subscribe = (listener: () => void) => {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  };

  readonly change = (part: Partial<Identity>) => {
    this.#identity = { ...this.#identity, ...part };
    for (const listener of this.#listeners) listener();
  };
}

/** 헤더에 넣을 수 있는 키의 모양 (서버의 규칙: 눈에 보이는 ASCII). 아니면 서버에 묻지 않아도 틀린 키다. */
export const canBeKey = (text: string) => /^[!-~]+$/.test(text);
