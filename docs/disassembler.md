# Disassembler

`osatool disassemble` prints a compiled script's bytecode, one function at
a time. It's for seeing exactly what a script was compiled to: when a
decompiled script doesn't recompile to the same bytecode, or to read a
construct the decompiler doesn't handle.

```shell
osatool disassemble sample.scpt
osatool disassemble ~/Downloads/<sha256>.zip   # a sample zip, read in memory (--zip-password, --zip-file)
```

```
=== data offset 3 ===
Function name : <Value type=object value=<Value type=event_identifier value=b'aevt'-b'oapp'…>>
Function arguments:  <empty or unknown>
 00000 PushMe
 00001 PushLiteral 0 # <Value type=object value=<Value type=constant value=0x70737866>>
 00005 MessageSend 2 # <Value type=object value=<Value type=event_identifier value=b'syso'-b'load'…>>
 00009 PopGlobal b'other_script'
 0000a StoreResult
```

Each function lists its name (an event identifier like `aevt/oapp` for
`on run`, or the handler's name), its arguments, then one instruction per
line: the offset, the opcode, its operand, and after `#` the literal it
refers to. Entries that aren't functions (properties, bindings) are shown
as values.

`osatool decompile -d` prints the same listing interleaved with decompiling,
which shows where decompilation goes wrong ([testing.md](testing.md#debugging)).

## Origin

The disassembler, and the loader the decompiler and emulator use to read
compiled scripts (`applescript_tools.disassembler.engine.fasparser`), are a
vendored copy of
[Jinmo/applescript-disassembler](https://github.com/Jinmo/applescript-disassembler)
with bug fixes: see its
[README](../applescript_tools/disassembler/README.md) and
[CHANGELOG](../applescript_tools/disassembler/CHANGELOG.md).
