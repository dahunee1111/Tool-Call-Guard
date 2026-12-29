import type { ReactNode } from "react";
import type { Load } from "../api/source.ts";
import type { Num, ResultsOut, Split } from "../api/types.ts";
import type { Build } from "../build.ts";
import type { At } from "../display/at.ts";
import { Claim, Figure, Fraction, Shown, ShownCode } from "../display/Shown.tsx";
import { Badge } from "../parts/Badge.tsx";
import { BarChart, type Bar } from "../parts/BarChart.tsx";
import { ChartPanel } from "../parts/ChartPanel.tsx";
import { DataRow, DataTable, FactTable } from "../parts/DataTable.tsx";
import { Icon, IconPlate } from "../parts/Icon.tsx";
import type { IconName } from "../parts/icons.ts";
import { IntervalAxis, IntervalChart } from "../parts/IntervalChart.tsx";
import { RateChart } from "../parts/RateChart.tsx";
import { Note, Section } from "../parts/Section.tsx";
import { HeldStamp } from "../parts/Stamp.tsx";
import styles from "./Results.module.css";
import { LoadedScreen } from "./Screen.tsx";

/** 가드를 켠 조건. */
const GUARD = "E";
const SPLIT_NAMES = { dev: "개발 집합", test: "시험 집합" };

const largest = (nums: Num[]) => Math.max(...nums.map((num) => num.value ?? 0));

export function Results({ build, load }: { build: Build; load: Load<ResultsOut> }) {
  return (
    <LoadedScreen
      name="결과"
      build={build}
      load={load}
      lead={
        <p>
          <Claim id="five-times">가드를 켠 조건과 끈 조건을 같은 과제에서 다섯 번씩 돌려 비교했습니다.</Claim> 비교할 조건과 지표는 결과를 보기 전에
          정했습니다.
        </p>
      }
    >
      {(at) => (
        <>
          <KeyNumbers at={at} />
          <Violations at={at} />
          <Recovery at={at.get("recovery")} />
          <PassRates at={at.get("splits")} />
          <Failures at={at.get("failures")} />
          <Expectations at={at.get("expectations")} />
          <MeasurementInfo at={at.get("measurement")} />
        </>
      )}
    </LoadedScreen>
  );
}

function TrialsPerCondition({ at }: { at: At<Num> }) {
  return (
    <Claim id="same-trial-count">
      조건마다 <Shown at={at} as="count" />시행
    </Claim>
  );
}

// ---------------------------------------------------------------- 핵심 숫자

/** 제목 띠에 걸친 판 넷. 값은 모두 아래 구역이 쓰는 것과 같은 자리에서 읽는다. */
function KeyNumbers({ at }: { at: At<ResultsOut> }) {
  const violations = splitOf(at, "dev").get("covered_violations");
  const [off, on] = [violations.find("조건 A", (row) => row.condition === "A"), violations.find("조건 E", (row) => row.condition === GUARD)];
  const [before, after] = [off.get("violation_trials"), on.get("violation_trials")];
  const guarded = at.get("recovery").find("조건 E", (row) => row.condition === GUARD);
  const main = splitOf(at, "test").get("comparisons").find("E 대 A", (c) => c.compare === GUARD && c.baseline === "A");
  const interval = main.get("interval");
  const failures = at.get("failures");
  return (
    <section className={styles.keys}>
      <KeyNumber
        icon="covered"
        name="게이트가 다루는 위반"
        value={
          <Figure
            spoken={
              <>
                <Shown at={before} as="count" />개에서 <Shown at={after} as="count" />개로
              </>
            }
          >
            <Shown at={before} as="count" /> → <Shown at={after} as="count" />
          </Figure>
        }
      >
        <Claim id="key-violations">
          개발 집합 <Shown at={off.get("n_trials")} as="count" />시행. 기록만 할 때와 막을 때입니다.
        </Claim>
      </KeyNumber>
      <KeyNumber icon="recovery" name="막힌 뒤 과제 통과" value={<Fraction part={guarded.get("passed")} whole={guarded.get("n")} />}>
        <Claim id="key-recovery">이유와 고치는 법을 돌려줄 때입니다.</Claim>
      </KeyNumber>
      <KeyNumber
        icon="passRate"
        name="최종 통과율의 차이"
        value={
          <>
            <Shown at={main.get("diff")} as="points" />
            %p
          </>
        }
      >
        <Claim id="key-difference">
          시험 집합의 E 대 A. <Shown at={interval.get("confidence")} as="confidence" /> 구간 <Shown at={interval.get("low")} as="points" />~
          <Shown at={interval.get("high")} as="points" />.
        </Claim>
      </KeyNumber>
      <KeyNumber icon="failures" name="게이트가 막을 수 있는 실패" value={<Fraction part={failures.get("covered_by_gates")} whole={failures.get("total")} />}>
        <Claim id="key-failures">시험 집합의 실패를 모두 읽고 나눴습니다.</Claim>
      </KeyNumber>
    </section>
  );
}

function KeyNumber({ icon, name, value, children }: { icon: IconName; name: string; value: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.key}>
      <div className={styles.keyName}>
        <IconPlate of={icon} size={36} />
        <p>{name}</p>
      </div>
      <p className={styles.keyValue}>{value}</p>
      <p className={styles.keyNote}>{children}</p>
    </div>
  );
}

// ---------------------------------------------------------------- 위반이 실행된 시행

interface ViolationBar {
  condition: string;
  name: At<string>;
  trials: At<Num>;
  /** 막은 시행의 수. 다루지 않는 위반에는 없다. */
  blocked?: At<Num>;
}

/** 가드를 켠 조건에서 0이면 이유를, 1 이상이면 빨간 막대와 글을 붙인다. */
function violationBar({ condition, name, trials, blocked }: ViolationBar): Bar {
  const bar = { name: <Shown at={name} as="text" />, at: trials, text: <Shown at={trials} as="count" /> };
  if (condition !== GUARD) return bar;
  return {
    ...bar,
    text:
      trials.value.value === 0 ? (
        bar.text
      ) : (
        <>
          {bar.text}
          <span className={styles.ran}>
            <Icon of="ranAnyway" size={16} />
            <span className="spoken">, </span>
          </span>
          <Claim id="guard-uncovered">가드를 켰지만 실행됨</Claim>
        </>
      ),
    alarm: true,
    zeroReason: blocked && <Claim id="guard-zero">{(blocked.value.value ?? 0) >= 1 ? "막아서 실행되지 않음" : "막을 호출이 없었음"}</Claim>,
  };
}

function Violations({ at }: { at: At<ResultsOut> }) {
  const [dev, test] = [splitOf(at, "dev"), splitOf(at, "test")];
  const [destination, baggage] = [at.get("uncovered_violations").item(0), at.get("uncovered_violations").item(1)];
  const covered = (split: At<Split>) =>
    split.get("covered_violations").items().map((row) =>
      violationBar({ condition: row.value.condition, name: row.get("label"), trials: row.get("violation_trials"), blocked: row.get("blocked_trials") }),
    );
  const [devBars, testBars] = [covered(dev), covered(test)];
  const uncoveredBars = destination.get("by_condition").items().map((row) =>
    violationBar({ condition: row.value.condition, name: row.get("label"), trials: row.get("trials") }),
  );
  const full = largest([...devBars, ...testBars, ...uncoveredBars].map((bar) => bar.at.value)); // 세 그림이 눈금 하나를 같이 쓴다
  const rare = test.get("covered_violations");
  const trials = (condition: string) => rare.find(`조건 ${condition}`, (row) => row.condition === condition).get("violation_trials");
  return (
    <Section
      first
      title="위반이 실행된 시행"
      lead={
        <>
          게이트가 다루는 위반은 가드가 막으면 실행되지 않습니다.{" "}
          <Claim id="guard-uncovered">게이트가 다루지 않는 위반은 가드를 켜도 그대로 실행됩니다.</Claim>
        </>
      }
    >
      <div className={styles.charts}>
        <ChartPanel
          icon="covered"
          title="다루는 위반, 개발 집합"
          scope={<TrialsPerCondition at={dev.get("covered_violations").item(0).get("n_trials")} />}
          foot="게이트가 막았을 쓰기 호출이 실제로 실행된 시행을 셉니다."
        >
          {(id) => <BarChart labelledBy={id} bars={devBars} full={full} unit="시행" />}
        </ChartPanel>
        <ChartPanel
          icon="covered"
          title="다루는 위반, 시험 집합"
          scope={<TrialsPerCondition at={rare.item(0).get("n_trials")} />}
          foot={
            <Claim id="test-violations-rare">
              시험 집합에는 게이트가 다루는 위반이 드물었습니다. <Shown at={trials("A")} as="count" />개와 <Shown at={trials(GUARD)} as="count" />개는 구별할
              수 없습니다.
            </Claim>
          }
        >
          {(id) => <BarChart labelledBy={id} bars={testBars} full={full} unit="시행" />}
        </ChartPanel>
        <ChartPanel
          icon="uncovered"
          title="다루지 않는 위반, 시험 집합"
          scope={<TrialsPerCondition at={destination.get("by_condition").item(0).get("n_trials")} />}
          foot={
            <Claim id="changed-destination">
              예약의 목적지를 바꾼 항공편 변경입니다 (정책 <Shown at={destination.get("policy_line")} as="policyLine" />
              ).
            </Claim>
          }
        >
          {(id) => <BarChart labelledBy={id} bars={uncoveredBars} full={full} unit="시행" />}
        </ChartPanel>
      </div>
      <Note>
        세 그림은 같은 눈금을 씁니다.{" "}
        <Claim id="baggage-fee">
          다루지 않는 위반 가운데 A와 B의 한 시행씩에서는 무료여야 할 수하물에 요금을 받는 호출도 실행됐습니다 (정책{" "}
          <Shown at={baggage.get("policy_line")} as="policyLine" />
          ).
        </Claim>{" "}
        <Claim id="held-back">둘 다 게이트 후보였다가 보류한 규칙입니다.</Claim>{" "}
        <Claim id="not-before-test">
          <Shown at={destination.get("policy_line")} as="policyLine" /> 위반은 시험 집합 이전의 실행에서 한 번도 나오지 않았습니다.
        </Claim>{" "}
        결과를 본 뒤라서 게이트를 더하지 않았습니다.
      </Note>
    </Section>
  );
}

const splitOf = (at: At<ResultsOut>, name: Split["split"]) => at.get("splits").find(SPLIT_NAMES[name], (s) => s.split === name);

// ---------------------------------------------------------------- 막힌 뒤에 과제를 끝냈나

function Recovery({ at }: { at: At<ResultsOut["recovery"]> }) {
  const first = at.item(0);
  return (
    <Section
      tone="panel"
      title="막힌 뒤에 과제를 끝냈나요"
      lead={
        <Claim id="recovery-better">
          막기만 하면 에이전트가 길을 잃는 일이 있습니다. 이유와 고치는 법을 함께 돌려주면 대부분 고쳐서 과제를 끝냈습니다.
        </Claim>
      }
    >
      <div className={styles.narrow}>
        <ChartPanel
          icon="recovery"
          title="막힌 시행 가운데 과제를 통과한 시행"
          scope={
            <>
              집중 실험,{" "}
              <Claim id="focus-size">
                과제 <Shown at={first.get("n_tasks")} as="count" />개를 <Shown at={first.get("trials_per_task")} as="count" />
                번씩
              </Claim>
            </>
          }
          foot={
            <>
              <Claim id="recovery-chart">
                막대는 통과한 비율이고 가는 선은 <Shown at={first.get("interval").get("confidence")} as="confidence" /> 구간입니다. 노란 막대가 가드의 기본
                설정입니다.
              </Claim>{" "}
              위반이 나오던 개발 과제를 보고 골랐으므로 전체 과제의 값이 아닙니다.
            </>
          }
        >
          {(id) => <RateChart labelledBy={id} rows={at.items()} guard={GUARD} />}
        </ChartPanel>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------- 통과율은 달라지지 않았다

/** 조건마다 무엇이 다른지. 같은 조건이 다시 나오면 되풀이한 실행이다. */
const CONDITIONS: Readonly<Record<string, string>> = {
  A: "게이트가 기록만 합니다",
  B: "정책 문구를 프롬프트에 덧붙입니다",
  E: "막고, 이유와 고치는 법을 줍니다",
};
const REPEATED = "같은 조건을 다시 돌려 잡음의 크기를 봅니다";

function PassRates({ at }: { at: At<ResultsOut["splits"]> }) {
  const splits = at.items();
  const devRows = at.find("개발 집합", (s) => s.split === "dev").get("rows").items();
  return (
    <Section
      title={<Claim id="within-noise">통과율은 달라지지 않았습니다</Claim>}
      lead={
        <>
          과제를 끝까지 맞게 처리한 비율입니다.{" "}
          <Claim id="within-noise">
            가드를 켜도 꺼도 잡음 범위 안이었습니다. 위반 자체가 드물어서 통과율로는 차이가 드러나지 않습니다.
          </Claim>
        </>
      }
    >
      <dl className={styles.conditions}>
        {devRows.map((row, i) => {
          const { condition } = row.value;
          const repeated = devRows.slice(0, i).some((before) => before.value.condition === condition);
          return (
            <div key={row.path}>
              <dt>
                <Badge yellow={condition === GUARD}>
                  <Shown at={row.get("label")} as="text" />
                </Badge>
              </dt>
              <dd>
                <Claim id="conditions">{repeated ? REPEATED : CONDITIONS[condition]}</Claim>
              </dd>
            </div>
          );
        })}
      </dl>
      <div className={styles.tables}>
        {splits.map((split) => (
          <PassRateTable key={split.path} at={split} />
        ))}
      </div>
      <Note>
        최종 통과율은 예약 DB와 대화 내용이 모두 맞은 시행의 비율이고, DB 통과율은 예약 DB만 본 값입니다.{" "}
        <Claim id="five-times">5번 모두 통과는 다섯 시행을 전부 통과한 과제의 비율입니다.</Claim> 보조 지표이고 구간은 계산하지 않았습니다.{" "}
        <Claim id="none-stopped">
          중간에 멈춘 시행은 모든 조건에서 <Shown at={at.item(0).get("rows").item(0).get("not_scored")} as="count" />
          개입니다.
        </Claim>{" "}
        <Claim id="test-a-once">시험 집합에서는 A를 한 번만 돌렸습니다.</Claim>
      </Note>
      <ChartPanel
        icon="passRate"
        title={
          <>
            조건 사이의 차이와{" "}
            <Claim id="one-confidence">
              <Shown at={at.item(0).get("comparisons").item(0).get("interval").get("confidence")} as="confidence" /> 구간
            </Claim>
          </>
        }
        scope="최종 통과율"
        foot={
          <>
            빨간 점선이 차이 없음입니다. 구간이 이 선을 지나면 차이가 있다고 말할 수 없습니다. <Claim id="all-cross-zero">일곱 구간 모두 선을 지납니다.</Claim>{" "}
            <Claim id="comparison-roles">
              <Badge yellow>대표</Badge>는 미리 정한 대표 비교, <Badge>보조</Badge>는 미리 정한 보조 비교, <Badge>잡음 바닥</Badge>은 같은 조건을 다시 돌린
              잡음의 크기입니다.
            </Claim>
          </>
        }
      >
        {() => (
          <>
            {splits.map((split) => (
              <IntervalChart
                key={split.path}
                caption={
                  <span>
                    {SPLIT_NAMES[split.value.split]} (<Shown at={split.get("n_tasks")} as="count" />
                    과제)
                  </span>
                }
                comparisons={split.get("comparisons").items()}
              />
            ))}
            <IntervalAxis />
          </>
        )}
      </ChartPanel>
    </Section>
  );
}

function PassRateTable({ at }: { at: At<Split> }) {
  const rows = at.get("rows");
  return (
    <ChartPanel
      icon="table"
      title={`통과율, ${SPLIT_NAMES[at.value.split]}`}
      scope={
        <>
          <Shown at={at.get("n_tasks")} as="count" />
          과제, <TrialsPerCondition at={rows.item(0).get("n_trials")} />
        </>
      }
      flush
    >
      {(id) => (
        <DataTable labelledBy={id} head={["조건", "최종 통과율", "DB 통과율", <Claim key="5" id="five-times">5번 모두 통과</Claim>]}>
          {rows.items().map((row) => {
            const guard = row.value.condition === GUARD;
            const final = <Shown at={row.get("final")} as="percent" />;
            return (
              <DataRow key={row.path} highlight={guard} name={<Shown at={row.get("label")} as="text" />}>
                <td>{guard ? <b>{final}</b> : final}</td>
                <td>
                  <Shown at={row.get("db")} as="percent" />
                </td>
                <td>
                  <Shown at={row.get("pass_hat_5")} as="percent" />
                </td>
              </DataRow>
            );
          })}
        </DataTable>
      )}
    </ChartPanel>
  );
}

// ---------------------------------------------------------------- 실패한 시행은 무엇이었나

const POLICY_VIOLATION = "정책 위반";

/** 정책 위반만 빨강이고, 게이트가 다루는 몫에 빗금을 겹친다. */
function failureBar(group: At<ResultsOut["failures"]["groups"][number]>, covered: At<Num>): Bar {
  const total = group.get("total");
  const bar = { name: <Shown at={group.get("name")} as="text" />, at: total, text: <Shown at={total} as="count" /> };
  if (group.value.name !== POLICY_VIOLATION) return bar;
  return {
    ...bar,
    text: (
      <>
        {bar.text}
        <span className={styles.wide}>
          <Claim id="failure-groups">
            , 이 가운데 게이트가 다루는 것 <Shown at={covered} as="count" />개
          </Claim>
        </span>
      </>
    ),
    alarm: true,
    part: covered,
  };
}

function Failures({ at }: { at: At<ResultsOut["failures"]> }) {
  const groups = at.get("groups");
  const covered = at.get("covered_by_gates");
  const omissions = groups.find("누락", (group) => group.name === "누락").get("total");
  const count = (condition: string) => <Shown at={at.get("by_condition").get(condition)} as="count" />;
  return (
    <Section
      tone="panel"
      title="실패한 시행은 무엇이었나요"
      lead={
        <>
          시험 집합에서 실패한 시행을 모두 읽고 나눴습니다. 게이트가 막을 수 있는 실패는 <Shown at={at.get("total")} as="count" />개 가운데{" "}
          <Shown at={at.get("covered_by_gates")} as="count" />
          개였습니다. <Claim id="other-failures">나머지는 호출을 막아서는 고칠 수 없는 실패이거나 게이트가 다루지 않는 위반입니다.</Claim>
        </>
      }
    >
      <div className={styles.narrow}>
        <ChartPanel
          icon="failures"
          title={
            <Claim id="failure-groups">
              시험 집합의 실패 <Shown at={at.get("total")} as="count" />개
            </Claim>
          }
          scope={
            <Claim id="failure-groups">
              A {count("A")}, B {count("B")}, E {count("E")}
            </Claim>
          }
          foot={
            <>
              <Claim id="failure-groups">
                빨간 막대의 빗금은 게이트가 다루는 위반 <Shown at={covered} as="count" />
                개입니다.
              </Claim>{" "}
              <Claim id="failure-groups">잘못된 거절은 정책이 허용하는 요청을 거절한 것입니다.</Claim>{" "}
              <Claim id="omissions-ambiguous">
                누락은 해야 할 쓰기를 하지 않은 것이고, <Shown at={omissions} as="count" />개 모두 분류표에 애매로 적었습니다.
              </Claim>{" "}
              <Claim id="failure-groups">
                맞는 유형 없음은 정책대로 거절했는데 사용자가 대안을 사양했거나, 사용자의 조건과 과제의 정답이 어긋난 경우입니다.
              </Claim>{" "}
              모델이 대화를 읽어 나눈 것이고 사람이 읽은 검증은 없습니다.
            </>
          }
        >
          {(id) => (
            <BarChart
              labelledBy={id}
              wide
              unit="개"
              bars={groups.items().map((group) => failureBar(group, covered))}
              full={largest(groups.value.map((group) => group.total))}
            />
          )}
        </ChartPanel>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------- 미리 적어 둔 예상, 측정 정보

function Expectations({ at }: { at: At<ResultsOut["expectations"]> }) {
  return (
    <Section
      title="미리 적어 둔 예상"
      lead={
        <>
          시험 집합을 열기 전에 적어 둔 <Claim id="two-expectations">예상 두 개</Claim>와 그 결과입니다.
        </>
      }
    >
      <ul className={styles.expectations}>
        {at.items().map((item) => (
          <li key={item.path}>
            <IconPlate of="expectation" />
            <div>
              <p>
                <b>
                  <Shown at={item.get("expectation")} as="text" />
                </b>
              </p>
              <p className={styles.outcome}>
                <Shown at={item.get("result")} as="sentence" />
              </p>
            </div>
            <HeldStamp held={item.get("held")} />
          </li>
        ))}
      </ul>
    </Section>
  );
}

function MeasurementInfo({ at }: { at: At<ResultsOut["measurement"]> }) {
  const bootstrap = at.get("bootstrap");
  const rows: [IconName, string, ReactNode][] = [
    ["agentModel", "에이전트 모델", <><ShownCode at={at.get("agent_llm")} as="text" />, <Shown at={at.get("agent_thinking")} as="setting" /></>],
    ["user", "사용자 시뮬레이터", <ShownCode at={at.get("user_llm")} as="text" />],
    ["airline", "벤치마크", <>τ²-bench 항공 도메인, 커밋 <ShownCode at={at.get("tau2_commit")} as="hash" /></>],
    ["repeats", "반복과 채점", <>과제마다 <Shown at={at.get("num_trials")} as="count" />회. 대화 내용은 <Shown at={at.get("communicate_scorer")} as="setting" />로 채점</>],
    [
      "interval",
      "구간",
      <>
        <Shown at={bootstrap.get("unit")} as="text" /> 부트스트랩 <Shown at={bootstrap.get("n")} as="count" />번,{" "}
        <Shown at={bootstrap.get("method")} as="setting" /> <Shown at={bootstrap.get("confidence")} as="confidence" />
      </>,
    ],
    [
      "frozenCode",
      "측정 코드",
      <>
        sha256 <ShownCode at={at.get("measured_code_sha256")} as="hash" />, 태그 <ShownCode at={at.get("measured_code_tag")} as="text" />
      </>,
    ],
    ["guard", "게이트 묶음", <>지문 <ShownCode at={at.get("gate_set_fingerprint")} as="hash" />, 게이트 <Shown at={at.get("gate_count")} as="count" />개</>],
  ];
  return (
    <Section tone="panel" title="측정 정보" lead="이 값이 같아야 같은 측정입니다. 설정 전체는 저장소의 docs/pre-test-freeze.md에 있습니다.">
      <FactTable label="측정 정보" rows={rows} />
    </Section>
  );
}
