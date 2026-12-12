# vim: sw=4 sts=4 et fileencoding=utf8 nomod
# Copyright 2013-2014 Andrew Bettison

r'''Usage:
    abo clean [-Dn] [<count>]
    abo list [-Ds] [<count>]
    abo get [-D] <email>...
    abo -h | --help
    abo --version

Options:
    -h --help               Show this message
       --version            Show version and exit
    -n --dry-run            Do not perform any mutating calls
    -D --debug              Log debug on stderr
    -s --summary            Only print summary
'''

version = '1.0'

from . import bootstrap_venv

import sys
import os
import logging

sys.path.append(os.path.join(sys.path[-1], 'docopt-ng'))
import docopt
from . import mailerlite
from . import settings

def main():
    logging.basicConfig(stream=sys.stderr, level=logging.DEBUG)
    options = Options()
    if not options.debug:
        logging.disable(logging.DEBUG)
    func = options.action_func()
    try:
        s = settings.load()
    except settings.Error as e:
        fatal(e)
    s.dry_run = options.dry_run
    func(options, mailerlite.Client(s))

class Options:
    def __init__(self):
        global version
        self.opts = docopt.docopt(__doc__, sys.argv[1:], version=version)
        if not self.opts['--debug']:
            logging.disable(logging.DEBUG)

    @property
    def debug(self):
        return bool(self.opts['--debug'])

    @property
    def dry_run(self):
        return bool(self.opts['--dry-run'])

    @property
    def summary(self):
        return bool(self.opts['--summary'])

    @property
    def count(self):
        count_str = self.opts['<count>']
        if count_str is None: return None
        if count_str.isdigit(): return int(count_str)
        fatal('invalid <count>')

    @property
    def emails(self):
        return self.opts['<email>']

    def action_func(self):
        for word, value in self.opts.items():
            if word.isalpha() and type(value) is bool and value:
                func = globals().get('action_' + word)
                if callable(func): return func
        fatal('unknown action: %s' % sys.argv[1])

def action_clean(options: Options, ml: mailerlite.Client):
    ml.clean_subscriber_names(limit=options.count)

def action_list(options: Options, ml: mailerlite.Client):
    subscribers = ml.get_subscribers(limit=options.count)
    if options.summary:
        ml.cache.print_summary()
    else:
        for subscriber in subscribers:
            print(f'{subscriber}')

def action_get(options: Options, ml: mailerlite.Client):
    for email in options.emails:
        subscriber = ml.get_subscriber(email)
        print(f'{subscriber}')

def fatal(message, status=1):
    print("%s: %s" % (os.path.basename(sys.argv[0]), message), file=sys.stderr)
    sys.exit(status)

if __name__ == '__main__':
    main()
