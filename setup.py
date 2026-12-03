from setuptools import setup, find_packages

setup(
    name="juSAR",
    version="0.0.1",
    description="Placeholder for juSAR - Juuri for SAR and SAtellite data.",
    long_description=open("README.md").read(),
    long_description_content_type="text/markdown",
    author="kactlabs",
    url="https://github.com/kactlabs/juSAR",
    packages=find_packages(),
    python_requires=">=3.8",
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
    ],
)
