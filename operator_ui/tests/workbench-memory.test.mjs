import test from "node:test";
import assert from "node:assert/strict";
import { MEMORY_KEY, formValues, readMemory, saveChanges } from "../src/workbenchMemory.js";

function store(raw = null) {
  return {
    getItem(key) {
      assert.equal(key, MEMORY_KEY);
      return raw;
    },
    setItem(key, value) {
      assert.equal(key, MEMORY_KEY);
      raw = value;
    },
  };
}

test("all four forms round-trip including advanced parameters and separate remote paths", () => {
  const storage = store();
  const initial = readMemory(storage);
  const edited = {
    ...initial, datasetName: "示例", collectionParent: "/data", task: "移动方块",
    source: "/data/示例/episodes", destination: "/dataset", convertPrompt: "pick", rate: "25",
    policy: "π0.5", trainMode: "remote", job: "trial", output: "/local", trainDataset: "/dataset",
    trainParams: { ...initial.trainParams, steps: "100", workers: "0", save: "50", log: "200" },
    remote: { ...initial.remote, host: "example.test", root: "/work", path: "/data", port: "2222" },
    remoteOutput: "/remote", remotePretrained: "/weights", inferPolicy: "π0.5",
    checkpoint: "/model", inferPrompt: "test", device: "cpu", initialPose: false,
    stateCenter: "/dataset/doc/state_center.json", replayPath: "/episode",
  };
  saveChanges(storage, initial, edited);
  assert.deepEqual(readMemory(storage), edited);
});

test("only explicit form keys are stored, even for remote task snapshots", () => {
  const storage = store();
  const initial = formValues();
  const unsafe = {
    ...initial, remotePassword: "sensitive", ssh_password: "sensitive", inferChecked: true,
    preflight: { result: { ok: true } }, inspectionId: "id", calibrationReady: true, tasks: {},
    remote: { ...initial.remote, password: "sensitive", ssh_password: "sensitive", token: "sensitive" },
    trainParams: { ...initial.trainParams, extra: "sensitive" },
  };
  saveChanges(storage, initial, unsafe);
  assert.deepEqual(JSON.parse(storage.getItem(MEMORY_KEY)), initial);
  assert.deepEqual(formValues(unsafe), initial);
});

test("invalid storage falls back safely and pi0.5 stays remote only", () => {
  const storage = store("{");
  assert.deepEqual(readMemory(storage), formValues());
  const data = formValues({
    datasetName: {}, remote: { host: 100 }, trainParams: { batch: [], steps: {} },
    taskMode: "other", device: null, initialPose: "false", policy: "π0.5", trainMode: "local",
  });
  assert.deepEqual(data, { ...formValues(), policy: "π0.5", trainMode: "remote" });
  saveChanges(storage, formValues(), data);
  assert.deepEqual(readMemory(storage), data);
});

test("auto pose is resolved again, while returning to manual keeps the displayed path", () => {
  const storage = store();
  const linked = { ...formValues(), autoStateCenter: true, stateCenter: "/auto.json" };
  saveChanges(storage, formValues(), linked);
  assert.equal(readMemory(storage).stateCenter, "");
  saveChanges(storage, linked, { ...linked, autoStateCenter: false });
  assert.equal(readMemory(storage).stateCenter, "/auto.json");
});

test("an older tab editing a field after clear does not restore unrelated paths", () => {
  const storage = store();
  const previous = { ...formValues(), checkpoint: "/old", remoteOutput: "/old/jobs" };
  saveChanges(storage, previous, { ...previous, task: "new" });
  assert.deepEqual(readMemory(storage), { ...formValues(), task: "new" });
});
