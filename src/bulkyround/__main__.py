import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .desk import Desk, principal
from .domain import COMMAND, TITLE
from .http_api import server
from .primitives import Problem, decode, record
from .domain import replay, sample_document


def accept_document(target):
    arg = target.add_argument
    arg('--input', default='-',help='指定 JSON 来源')
    return target


def parser():
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument('--db', default=os.environ.get('DESK_DB','state/catalog.sqlite3'), type=Path)
    actions = parser.add_subparsers(required=True)
    accept_document(actions.add_parser(COMMAND)).set_defaults(handler=ask)
    for command, method in [('import','stage'),('publish','release'),('rollback','restore'),('signal','update')]:
        accept_document(actions.add_parser(command)).set_defaults(handler=write,method=method)
    for label,handler in [('status',state),('bootstrap',initial),('demo',walk)]:
        actions.add_parser(label).set_defaults(handler=handler)
    network = actions.add_parser('serve')
    network.add_argument('--bind',default='127.0.0.1')
    network.add_argument('--port',type=int,default=8000)
    network.set_defaults(handler=network_main)
    for sub in actions.choices.values():
        if sub.prog.endswith(' '+COMMAND):
            sub.add_argument('--role',default='reader',choices=['reader','reviewer','operator'])
    return parser


def load(name):
    stream = sys.stdin if name == '-' else None
    raw = stream.read() if stream else Path(name).read_text(encoding='utf-8')
    return record(decode(raw),'input')


def write(args):
    unpacked = load(args.input)
    handler = getattr(Desk(args.db),args.method)
    return handler(unpacked)


def ask(args):
    return Desk(args.db).lookup(load(args.input),principal(args.role))


def walk(args):
    with TemporaryDirectory(prefix='replay-') as clean:
        return replay(Desk(Path(clean).joinpath('bulkyround.sqlite3')))


def state(args):
    return Desk(args.db).inspect()


def initial(args):
    return Desk(args.db).bootstrap(sample_document())


def network_main(args):
    return server(Desk(args.db),args.bind,args.port)


def perform(args):
    return args.handler(args)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = perform(args)
    except Problem as error:
        print(json.dumps(error.response(),ensure_ascii=False),file=sys.stderr)
        return 2
    except OSError as error:
        print(json.dumps({'error':'LOCAL_IO_ERROR','detail':str(error)},ensure_ascii=False),file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    if result is not None:
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
