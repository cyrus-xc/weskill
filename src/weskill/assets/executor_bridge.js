
const bridgeKeepalive = {};
const queryExports = rpc.exports;
let bridgeNoopRuns = 0;
const bridgeExports = {
  setup(path) {
    if (Process.arch !== nativeTarget.frida_arch || Process.pointerSize !== 8) throw new Error('Client architecture differs from selected profile');
    const main = Process.getModuleByName('wechat');
    const entry = main.base.add(nativeTarget.post);
    const expected = nativeTarget.post_prologue.match(/../g).map(x => parseInt(x, 16));
    expected.forEach((byte, index) => {
      if (entry.add(index).readU8() !== byte) throw new Error('Post prologue mismatch');
    });
    const app = main.base.add(nativeTarget.app).readPointer();
    const executor = app.add(0x290).readPointer();
    if (executor.isNull()) throw new Error('Application executor is null');
    const module = Module.load(path);
    const fn = (name, ret, args) => new NativeFunction(module.getExportByName(name), ret, args);
    const countSize = fn('rh_counts_size', 'uint64', [])().toNumber();
    const captureSize = fn('rh_capture_size', 'uint64', [])().toNumber();
    const counts = Memory.alloc(countSize);
    counts.writeByteArray(new Uint8Array(countSize));
    const capture = Memory.alloc(captureSize);
    const submit = fn('rh_submit_callback', 'int', Array(9).fill('pointer'));
    const idle = fn('rh_is_idle', 'int', ['pointer']);
    const live = fn('rh_live_tasks', 'uint64', ['pointer']);
    const tid = fn('rh_counts_last_tid', 'int64', ['pointer']);
    const noop = new NativeCallback(user => {
      bridgeNoopRuns++;
      send({kind: 'executor_noop', tid: Process.getCurrentThreadId()});
    }, 'void', ['pointer']);
    Object.assign(bridgeKeepalive, {main, executor, module, counts, capture, submit, idle, live, tid, noop});
    return {callerTid: Process.getCurrentThreadId(), countSize, captureSize};
  },
  submitTask(task) {
    const b = bridgeKeepalive;
    if (!b.idle(b.counts)) throw new Error('Executor probe is still active');
    const callback = task === null ? b.noop : ptr(task);
    return b.submit(b.executor, b.main.base.add(nativeTarget.post), b.main.base.add(nativeTarget.location),
      b.main.base.add(nativeTarget.weak_release), callback, ptr(0), b.capture, b.counts,
      b.main.base.add(nativeTarget.type_info).readPointer());
  },
  bridgeStatus() {
    const b = bridgeKeepalive;
    return {idle: b.idle(b.counts) !== 0, live: b.live(b.counts).toString(),
      tid: b.tid(b.counts).toString(), invokes: b.counts.add(24).readU64().toString(),
      allocations: b.counts.readU64().toString(), frees: b.counts.add(40).readU64().toString(),
      noopRuns: bridgeNoopRuns};
  }
};
rpc.exports = Object.assign({}, queryExports, bridgeExports);
