import argparse
from importlib.metadata import PackageNotFoundError, version

from . import subset_particles
from . import reset_cache



def build_common_args(parser):
    parser.add_argument('-p', '--project-dir', default='.')
    parser.add_argument('-q', '--quiet', action='store_true', default=False)


def get_version():
    try:
        return version('relion-helper')
    except PackageNotFoundError:
        # Running from a source tree that was never installed.
        return 'unknown'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--version', action='version',
                        version=f'%(prog)s {get_version()}')
    parser.set_defaults(func = lambda _: parser.print_help())
    commands = parser.add_subparsers()

    reset_cache_parser = commands.add_parser('reset-cache',
                                             description=reset_cache.help)
    build_common_args(reset_cache_parser)
    reset_cache_parser.set_defaults(func=reset_cache.run)
    reset_cache.build_args(reset_cache_parser)

    subset_particles_parser = commands.add_parser('subset-particles')
    subset_particles_parser.set_defaults(func=subset_particles.run)
    subset_particles.build_args(subset_particles_parser)

    args = parser.parse_args()
    args.func(args)

if __name__ == '__main__':
    main()
