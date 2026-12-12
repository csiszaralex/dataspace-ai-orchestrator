#!/usr/bin/env perl
# latexmk needs bibtex to resolve `bib/mybib.bib` and `huplain.bst`
# (both located in src/) even though, with -cd -outdir=build, bibtex
# is invoked with its working directory set to the build/ output
# folder (so that the \include-generated content/*.aux paths, which
# are relative to build/, resolve correctly). Extend BIBINPUTS /
# BSTINPUTS with the absolute src/ path so both resolve regardless
# of bibtex's actual working directory.
use Cwd 'getcwd';

# This rc file is read before the -cd option (if any) changes the
# working directory, so getcwd() here is the directory this rc file
# lives in (docs/thesis), as long as latexmk is invoked from there.
my $srcdir = getcwd() . '/src';

# Under Git Bash, perl reports a POSIX path (/d/...), which MiKTeX's
# bibtex cannot open. Turn it into the drive-letter form (D:/...).
$srcdir =~ s{^/([A-Za-z])/}{$1:/};

# The current directory comes first on purpose. bibtex also resolves the
# \include-generated content/*.aux files through BIBINPUTS, so with src/
# alone it would read stale aux files left in src/ by a build that ran
# without -outdir, and silently drop the citations of the chapters.
$ENV{'BIBINPUTS'} = ".;$srcdir;" . ($ENV{'BIBINPUTS'} // '');
$ENV{'BSTINPUTS'} = "$srcdir;" . ($ENV{'BSTINPUTS'} // '');
