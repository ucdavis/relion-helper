import glob
import os
import shlex
import shutil
import sys

from rich.console import Console

from .utils import working_dir

# soft_wrap: do not break long paths across lines when output is piped.
console = Console(stderr=True, soft_wrap=True, highlight=False)


def pprint(*args, file=None):
    console.print(*args)

help = '''
Updates a Relion project's cached GUI entries with values pulled from
the appropriate environment variables. Use when a different Relion module
was previously used for the given project.
'''

# GUI cache option => environment variable that supplies its default.
# Not every Relion module defines every variable: options whose variable is
# unset are left as they are.
ENV_MAPPING = {'fn_ctffind_exe':    'RELION_CTFFIND_EXECUTABLE',
               'fn_gctf_exe':       'RELION_GCTF_EXECUTABLE',
               'fn_motioncor2_exe': 'RELION_MOTIONCOR2_EXECUTABLE',
               'fn_resmap':         'RELION_RESMAP_EXECUTABLE',
               'fn_topaz_exec':     'RELION_TOPAZ_EXECUTABLE',  # Relion 4
               'fn_topaz_exe':      'RELION_TOPAZ_EXECUTABLE',  # Relion 5
               'python_exe':        'RELION_PYTHON_EXECUTABLE',
               'scratch_dir':       'RELION_SCRATCH_DIR',
               'qsubscript':        'RELION_QSUB_TEMPLATE',
               'qsub':              'RELION_QSUB_COMMAND',
               'queuename':         'RELION_QUEUE_NAME',
               'do_queue':          'RELION_QUEUE_USE'}

MAX_QSUB_EXTRA = 9


class Delete:
    '''Sentinel: the option does not exist under the current module.'''


def as_yes_no(value):
    return 'Yes' if value.strip().lower() in ('yes', 'true', '1') else 'No'


def qsub_extra_count():
    '''Number of extra qsub fields the module defines, or None if unknown.'''
    count = os.getenv('RELION_QSUB_EXTRA_COUNT')
    if count is not None:
        try:
            return int(count)
        except ValueError:
            pprint(f'[yellow]Warning:[/yellow] ignoring non-integer '
                   f'$RELION_QSUB_EXTRA_COUNT={count!r}', file=sys.stderr)
    return None


def build_opt_mapping():
    '''Map each known cache option to (new value, environment variable).

    The value is a string to set, None to leave the option alone (the
    module does not define its variable), or Delete to remove it.
    '''
    opt_mapping = {}
    for opt, env_var in ENV_MAPPING.items():
        value = os.getenv(env_var)
        if value is not None and opt == 'do_queue':
            value = as_yes_no(value)
        opt_mapping[opt] = (value, env_var)

    n_extra = qsub_extra_count()
    for extra in range(1, MAX_QSUB_EXTRA + 1):
        env_var = f'RELION_QSUB_EXTRA{extra}_DEFAULT'
        value = os.getenv(env_var)
        if value is None:
            if n_extra is None:
                # Without a count, fall back on whether the field is labelled.
                defined = os.getenv(f'RELION_QSUB_EXTRA{extra}') is not None
            else:
                defined = extra <= n_extra
            if not defined:
                value = Delete
        opt_mapping[f'qsub_extra{extra}'] = (value, env_var)

    return opt_mapping


def build_args(parser):
    pass


def format_value(value):
    '''Quote a value for a STAR file only when it needs it.'''
    if value == '' or any(c.isspace() for c in value) or value[0] in '"\'#;_':
        return '"{0}"'.format(value.replace('"', ''))
    return value


def process_line(line, filename, lineno, opt_mapping, quiet, skipped):
    '''Return the line to write back (None to drop it) and whether it changed.'''
    try:
        tokens = shlex.split(line)
    except ValueError:
        # Unbalanced quotes or similar: not ours to interpret, pass through.
        return line, False

    if len(tokens) != 2 or tokens[0] not in opt_mapping:
        return line, False

    name, old_value = tokens
    new_value, env_var = opt_mapping[name]

    def header():
        pprint(f'> {filename}:[magenta]{lineno}[/magenta]:', file=sys.stderr)

    if new_value is Delete:
        if not quiet:
            header()
            pprint(f'  {name}: [red]not used by this module, deleting.[/red]',
                   file=sys.stderr)
        return None, True

    if new_value is None:
        skipped.setdefault(env_var, set()).add(name)
        return line, False

    new_value = new_value.strip()
    if old_value.strip() == new_value:
        return line, False

    if not quiet:
        header()
        pprint(f'  {name}: [yellow]{old_value or chr(34) * 2}[/yellow] => '
               f'[green]{new_value or chr(34) * 2}[/green]', file=sys.stderr)
    return f'{name} {format_value(new_value)} \n', True


def process_file(filename, opt_mapping, quiet, skipped):
    '''Rewrite one cache file; return the number of changed lines.

    The new content is built in memory and swapped in with an atomic
    rename, so an error or interrupt never leaves a truncated cache file.
    The original is kept as <filename>.bak, only when something changed.
    '''
    with open(filename) as fp:
        lines = fp.readlines()

    new_lines, n_changes = [], 0
    for lineno, line in enumerate(lines, 1):
        new_line, changed = process_line(line, filename, lineno, opt_mapping,
                                         quiet, skipped)
        n_changes += changed
        if new_line is not None:
            new_lines.append(new_line)

    if n_changes:
        tmp = filename + '.tmp'
        with open(tmp, 'w') as fp:
            fp.writelines(new_lines)
        shutil.copymode(filename, tmp)
        shutil.copy2(filename, filename + '.bak')
        os.replace(tmp, filename)

    return n_changes


def run(args):
    if not any(name.startswith('RELION_') for name in os.environ):
        pprint('[bold red]No $RELION_* variables are defined[/bold red]; '
               'load a relion module first.', file=sys.stderr)
        sys.exit(1)

    if not os.path.isdir(args.project_dir):
        pprint(f'[bold red]{args.project_dir}[/bold red] is not a directory.',
               file=sys.stderr)
        sys.exit(1)

    opt_mapping = build_opt_mapping()
    skipped = {}

    with working_dir(args.project_dir):
        cache_files = sorted(glob.glob('.gui_*job.star'))
        if not cache_files:
            print('No .gui_*job.star cache files found; is this a Relion '
                  'project directory?', file=sys.stderr)
            return

        n_changes = 0
        for filename in cache_files:
            try:
                n_changes += process_file(filename, opt_mapping, args.quiet,
                                          skipped)
            except (OSError, UnicodeDecodeError) as e:
                pprint(f'[yellow]Warning:[/yellow] skipping {filename}: {e}')

    if skipped and not args.quiet:
        for env_var, names in sorted(skipped.items()):
            pprint(f'[yellow]Note:[/yellow] ${env_var} is not set by the '
                   f'loaded module; left {", ".join(sorted(names))} unchanged.',
                   file=sys.stderr)

    if n_changes == 0:
        print('No changes made, project configuration matches current Relion module.',
              file=sys.stderr)
