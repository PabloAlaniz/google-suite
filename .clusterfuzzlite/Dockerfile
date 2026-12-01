# ClusterFuzzLite build image: Python with atheris preinstalled (see fuzz/).
FROM gcr.io/oss-fuzz-base/base-builder-python@sha256:555fd42d9373f7ca4b3dcc1f2f7c7e38b77c614ebe34a127967e08d83d7f6fae
COPY . $SRC/google-suite
WORKDIR $SRC/google-suite
COPY .clusterfuzzlite/build.sh $SRC/
