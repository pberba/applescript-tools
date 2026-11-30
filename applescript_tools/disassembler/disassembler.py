#!/usr/bin/env python3

from __future__ import print_function
import struct
import sys
from .engine.util import opcodes, comments

from .engine.fasparser import Loader



# Some hardcoded offset in apple script binary
# root -> (<function index> -> (name, ..., literal, code))
ROOT_OFFSET = -1

# function object
NAME_OFFSET = 0
ARGS_OFFSET = 2
LITERAL_OFFSET = 5
CODE_OFFSET = 6



def main(path=None, tree=None):
    """Print the disassembly of the script at `path` (or of an already
    loaded object `tree`, e.g. from `applescript_tools.loading.load_bytes`)."""
    f = tree if tree is not None else Loader().load(path or sys.argv[1])

    root = f[ROOT_OFFSET]


    # assert code['kind'] == 'untypedPointerBlock'  # I think it doesn't matter
    def disassemble(function_offset):  # function number
        state = {'pos': 0, 'tab': 0}
        function = root[function_offset]
        if type(function) is not list:
            print("<not a function>")
            return
        if len(function) < 7:
            print("<maybe binding?>", function)
            return

        literals = function[LITERAL_OFFSET + 1]
        name = function[NAME_OFFSET + 1]
        args = function[ARGS_OFFSET + 1]
        print('Function name :', name)
        print('Function arguments: ', end=' ')

        _args = []
        if isinstance(args, list) and len(args) >= 3 and isinstance(args[2], list):
            print(args[2][1:])
            _args = args[2][1:]
        else:
            print('<empty or unknown>')
        code = bytearray(function[CODE_OFFSET + 1].value)

        def word():
            r = struct.unpack(">H", code[state['pos']:state['pos'] + 2])[0]
            state['pos'] += 2
            return r - 0x10000 if r & 0x8000 else r

        def literal(x):
            x &= 0xFFFF  # literal indices are unsigned (word() sign-extends)
            if x >= len(literals):
                return '[L%d]' % x
            return literals[x]

        def variable(x, local=False):
            if local and len(_args) > x:
                return '[var_%d (%r)]' % (x, _args[x])
            return '[var_%d]' % x

        while state['pos'] < len(code):
            print(" " * state['tab'] * 4, '%05x' % state['pos'], end=' ')
            _curr_pos = state['pos']
            c = code[state['pos']]
            state['pos'] += 1
            op = opcodes[c]
            print(op, end=' ')
            # print ops for each instruction
            # Branch targets are relative to the byte after the opcode.
            if op == 'Jump':
                print(hex(_curr_pos + 1 + word()), end=' ')
            elif op == 'PushLiteral':
                print(c & 0xf, '#', literal(c & 0xf), end=' ')
            elif op == 'PushLiteralExtended':
                v = word()
                print(v, '#', literal(v), end=' ')
            elif op in ['Push0', 'Push1', 'Push2', 'Push3']:
                pass
            elif op == 'PushIt':
                pass
            elif op == 'PushGlobal':
                v = literal(c & 0xf)
                print(v, end=' ')
            elif op == 'PushGlobalExtended':
                v = literal(word())
                print(v, end=' ')
            elif op == 'PopGlobal':
                print(literal(c & 0xf), end=' ')
            elif op == 'PopGlobalExtended':
                print(literal(word()), end=' ')
            elif op == 'PopVariable':
                print(variable(c & 0xf, True), end=' ')
            elif op == 'PopVariableExtended':
                print(variable(word(), True), end=' ')
            elif op == 'Tell':
                print(word(), end=' ')
                state['tab'] += 1
            elif op == 'Subtract':
                pass
            elif op == 'Add':
                pass
            elif op == 'Equal':
                pass
            elif op == 'NotEqual':
                pass
            elif op == 'Concatenate':
                pass
            elif op == 'Remainder':
                pass
            elif op == 'Divide':
                pass
            elif op == 'Multiply':
                pass
            elif op == 'LessThanOrEqual':
                pass
            elif op == 'LessThan':
                pass
            elif op == 'GreaterThan':
                pass
            elif op == 'Contains':
                pass
            elif op == 'Exit':
                pass
            elif op == 'Power':
                pass
            elif op == 'Negate':
                pass
            elif op == 'PushUndefined':
                pass
            elif op == 'PushVariable':
                print(variable(c & 0xf, True), end=' ')
            elif op == 'PushVariableExtended':
                print(variable(word(), True))
            elif op in ('MakeObjectAlias', 'MakeComp'):
                t = c - 23
                print(t, '# ' + comments.get(t, '<Unknown>'))
            elif op == 'SetData':
                pass
            elif op == 'GetData':
                pass
            elif op == 'Dup':
                pass
            elif op in ('TestIf', 'And', 'Or'):
                print(hex(_curr_pos + 1 + word()), end=' ')
            elif op == 'MessageSend':
                v = word()
                print(v, '#', literal(v), end=' ')
            elif op == 'StoreResult':
                pass
            elif op == 'PositionalMessageSend':
                v = word()
                print(v, '#', literal(v), end=' ')
            elif op == 'LinkRepeat':
                v = word() + (_curr_pos + 1)
                print(hex(v))
            elif op == 'EndTell':
                state['tab'] -= 1
                pass
            elif op in ('RepeatInRange', 'RepeatInCollection'):
                print(word(), end=' ')
            elif op in ('Consider', 'Of', 'MatchLiteral', 'BeginTransaction'):
                # 2 bytes of static data skipped by the interpreter
                print(word(), end=' ')
            elif op in ('DefineProcedure', 'DefineClosure', 'DefineProperty',
                        'Continue', 'PositionalContinue'):
                v = word()
                print(v, '#', literal(v), end=' ')
            elif op == 'Return':
                pass
            elif op == 'MakeVector':
                pass
            elif op == 'Coerce':
                pass
            elif op == 'PushMe':
                pass
            elif op == 'GreaterThanOrEqual':
                pass
            elif op == 'RepeatWhile':
                pass
            elif op == 'Pop':
                pass
            elif op == 'Quotient':
                pass
            elif op == 'DefineActor':
                print(hex(word()), end=' ')
            elif op == 'EndDefineActor':
                pass
            elif op == 'PushMinus1':
                pass
            elif op == 'MakeRecord':
                pass
            elif op == 'ErrorHandler':
                print(_curr_pos + 1 + word(), end=' ')
                state['tab'] += 1
            elif op == 'EndErrorHandler':
                print(_curr_pos + 1 + word(), end=' ')
                state['tab'] -= 1
            elif op == 'HandleError':
                print(word(), word(), end=' ')
            elif op == 'StartsWith':
                pass
            elif op == 'EndsWith':
                pass
            elif op == 'PushParentVariable':
                print(word(), variable(word()), end=' ')
            elif op == 'PopParentVariable':
                print(word(), variable(word()), end=' ')
            elif op == 'GetResult':
                pass
            else:
                print('<disassembler not implemented>', end=' ')
            print()

    for cur_function_offset in range(2, len(root)):
        print('=== data offset %d ===' % cur_function_offset)
        disassemble(cur_function_offset)


def cli(argv=None, prog="applescript_disassemble"):
    """`osatool disassemble` (also `applescript_disassemble`)."""
    import argparse
    import os
    import zipfile

    ap = argparse.ArgumentParser(prog=prog, description="Print the bytecode of a compiled AppleScript, function by function.")
    ap.add_argument("scpt", help="a compiled .scpt, a .scptd/.app bundle, or a zip holding one (e.g. from VirusTotal, "
                    "read in memory)")
    ap.add_argument("--zip-password", default="infected",
                    help="password of an encrypted zip (default 'infected'); AES zips need pyzipper")
    ap.add_argument("--zip-file", metavar="PATH", help="the script inside a zip, when it holds several")
    args = ap.parse_args(argv)
    if os.path.isfile(args.scpt) and zipfile.is_zipfile(args.scpt):
        from applescript_tools import loading

        sample = loading.read_zip(args.scpt, args.zip_password, args.zip_file)
        if not loading.is_compiled(sample.data):
            raise SystemExit(f"{sample.member} is not a compiled AppleScript")
        main(tree=loading.load_bytes(sample.data))
        return 0
    from applescript_tools.jxa import resolve_script_path

    main(resolve_script_path(args.scpt))
    return 0

if __name__ == '__main__':
    cli()
