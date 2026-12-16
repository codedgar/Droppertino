from droppertino import __version__
from codecs import open
from os.path import abspath, dirname, join
from setuptools import find_packages, setup

this_dir = abspath(dirname(__file__))
with open(join(this_dir, "README.md"), encoding="utf-8") as file:
    long_description = file.read()

setup(
    name="droppertino",
    version=__version__,
    python_requires=">=3.11",
    description="Send and receive files, folders, photos, and links between Linux and nearby Macs and iPhones over AirDrop (a fork of OpenDrop)",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/codedgar/droppertino",
    project_urls={
        "Source": "https://github.com/codedgar/droppertino",
        "Upstream (OpenDrop)": "https://github.com/seemoo-lab/opendrop",
        "Research Paper": "https://usenix.org/conference/usenixsecurity19/presentation/stute",
    },
    author="The Open Wireless Link Project (OpenDrop); Edgar Pérez (Droppertino)",
    maintainer="Edgar Pérez",
    classifiers=[
        "License :: OSI Approved :: GNU General Public License v3 (GPLv3)",
        "Operating System :: MacOS",
        "Operating System :: POSIX :: Linux",
        "Natural Language :: English",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
        "Programming Language :: Python :: 3.14",
        "Programming Language :: Python :: 3.15",
    ],
    keywords="cli",
    packages=find_packages(exclude=["docs"]),
    package_data={"droppertino": ["certs/*.pem"]},
    install_requires=[
        "Pillow",
        "fleep",
        "ifaddr",
        "libarchive-c",
        "requests",
        "requests_toolbelt",
        "zeroconf>=0.24.2",
    ],
    entry_points={
        "console_scripts": [
            "droppertino=droppertino.cli:main",
        ],
    },
)
