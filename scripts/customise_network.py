# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText:  PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from shutil import copy2

copy2(str(snakemake.input[0]), str(snakemake.output[0]))
