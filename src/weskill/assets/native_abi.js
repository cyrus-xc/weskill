// Resolve only addresses qualified for the selected, hash-bound image.
function nativeOffset(armOffset) {
  if (nativeTarget.frida_arch === 'arm64') return armOffset;
  const entry = (nativeTarget.native_offsets || {})[armOffset];
  if (!entry) throw new Error('Native entry not ported for this build: ' + armOffset.toString(16));
  return entry.offset;
}
function nativeAddress(armOffset) {
  return Process.getModuleByName('wechat').base.add(nativeOffset(armOffset));
}
function nativeValidate(armOffset, armWords) {
  const address = nativeAddress(armOffset);
  if (nativeTarget.frida_arch === 'arm64') {
    armWords.forEach((word, i) => { if (address.add(i * 4).readU32() !== word) throw new Error('Native ARM64 entry mismatch'); });
  } else {
    const bytes = nativeTarget.native_offsets[armOffset].prologue.match(/../g).map(x => parseInt(x, 16));
    bytes.forEach((byte, i) => { if (address.add(i).readU8() !== byte) throw new Error('Native x86-64 entry mismatch'); });
  }
  return address;
}
function nativeSretBridge() {
  const helper = bridgeKeepalive.module.enumerateSymbols().find(s => s.name === 'rh_post_x8');
  if (!helper) throw new Error('Native sret bridge unavailable');
  if(nativeTarget.frida_arch==='arm64'&&(helper.address.readU32()!==0xaa0403e8||helper.address.add(4).readU32()!==0xd61f00a0))throw new Error('Native ARM64 sret bridge mismatch');
  return new NativeFunction(helper.address, 'void', Array(6).fill('pointer'));
}
