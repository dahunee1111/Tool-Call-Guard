import type { Load } from "../api/source.ts";
import type { LimitsOut } from "../api/types.ts";
import type { Build } from "../build.ts";
import type { At } from "../display/at.ts";
import { Shown } from "../display/Shown.tsx";
import { OutsideButton } from "../parts/Action.tsx";
import { IconPlate } from "../parts/Icon.tsx";
import { limitGroupIcon, limitIcon } from "../parts/pickIcon.ts";
import { REPOSITORY } from "../repository.ts";
import styles from "./Limits.module.css";
import { LoadedScreen } from "./Screen.tsx";

type Group = LimitsOut["groups"][number];

/** 한계: 묶음과 항목의 글은 모두 응답에서 온다. */
export function Limits({ build, load }: { build: Build; load: Load<LimitsOut> }) {
  return (
    <LoadedScreen name="한계" build={build} load={load} lead={<p>이 프로젝트가 보이지 못한 것과, 결과를 믿어도 되는 범위를 적습니다.</p>}>
      {(at) => (
        <>
          {at.get("groups").items().map((group) => (
            <LimitGroup key={group.path} at={group} />
          ))}
          <section className={styles.document}>
            <OutsideButton href={`${REPOSITORY}/blob/main/docs/limitations.md`}>한계 문서 전체 읽기 (저장소)</OutsideButton>
          </section>
        </>
      )}
    </LoadedScreen>
  );
}

function LimitGroup({ at }: { at: At<Group> }) {
  const icon = limitGroupIcon(at.value.title);
  return (
    <section className={styles.group}>
      <div className={styles.name}>
        {icon && <IconPlate of={icon} />}
        <h2>
          <Shown at={at.get("title")} as="text" />
        </h2>
      </div>
      <ul className={styles.items}>
        {at.get("items").items().map((item) => (
          <li key={item.path}>
            <IconPlate of={limitIcon(item.value.id)} size={40} white />
            <div>
              <h3>
                <Shown at={item.get("title")} as="sentence" />
              </h3>
              <p>
                <Shown at={item.get("body")} as="sentence" />
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
