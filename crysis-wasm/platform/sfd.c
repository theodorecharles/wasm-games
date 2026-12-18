// Independent streams for the front end and two campaign monitor materials.
// Each libavformat context gets a seekable slice reader for
// the local SFD, never an external URL or a second copy of the entire file.
#include <emscripten.h>
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/imgutils.h>
#include <math.h>
#include <stdint.h>
#include <string.h>

EM_JS(int, sfd_read, (int slot, int pos, uint8_t *output, int n), {
    try {
        const b=Module['slice'](slot,pos,n);
        HEAPU8.set(b,output);
        return b.length;
    } catch(e) { console.warn('SFD read',e);return -1; }
});
EM_JS(void,sfd_pcm,(int slot,const int16_t *data, int frames, int rate),{
    Module['pcm'](slot,HEAP16.slice(data>>>1,(data>>>1)+2*frames),rate);
});

typedef struct {
    int slot;
    AVFormatContext *format;
    AVIOContext *io;
    AVCodecContext *video,*audio;
    AVPacket *packet;
    AVFrame *frame;
    int cursor,length,vi,ai,drain,flushing,pcm_frames,rate;
    int width,height;
    int16_t pcm[4096];
    uint8_t *yuv;
    double video_origin,next_time,step;
} Movie;

// Only the files explicitly accepted by cinema.mjs get a decoder. FFmpeg's
// demuxer calls back with this slot's own position, even during an open.
static Movie streams[3];
static Movie *movie(int slot) {
    return (unsigned)slot<3?&streams[slot]:NULL;
}

static int read_bytes(void *opaque,uint8_t *to,int n) {
    Movie *s=opaque;
    if(s->cursor>=s->length)return AVERROR_EOF;
    n=sfd_read(s->slot,s->cursor,to,FFMIN(n,s->length-s->cursor));
    if(n<=0)return AVERROR(EIO);
    s->cursor+=n;
    return n;
}
static int64_t seek_bytes(void *opaque,int64_t offset,int mode) {
    Movie *s=opaque;
    if(mode&AVSEEK_SIZE)return s->length;
    mode &= ~AVSEEK_FORCE;
    if(mode==SEEK_CUR)offset+=s->cursor;
    else if(mode==SEEK_END)offset+=s->length;
    else if(mode!=SEEK_SET)return AVERROR(EINVAL);
    if(offset<0 || offset>s->length)return AVERROR(EINVAL);
    return s->cursor=(int)offset;
}

EMSCRIPTEN_KEEPALIVE void sfd_close(int slot) {
    Movie *s=movie(slot);
    if(!s)return;
    avcodec_free_context(&s->video);
    avcodec_free_context(&s->audio);
    avformat_close_input(&s->format);
    if(s->io)av_freep(&s->io->buffer);
    avio_context_free(&s->io);
    av_packet_free(&s->packet);
    av_frame_free(&s->frame);
    av_freep(&s->yuv);
    s->slot=slot;
    s->vi=s->ai=s->drain=-1;
    s->rate=s->pcm_frames=s->cursor=s->length=s->flushing=s->width=s->height=0;
    s->next_time=0;
    s->video_origin=NAN;
}
static AVCodecContext *open_stream(Movie *s,enum AVCodecID id,int *index) {
    const AVCodec *codec=avcodec_find_decoder(id);
    if(!codec)return NULL;
    for(unsigned i=0;i<s->format->nb_streams;i++) {
        AVStream *stream=s->format->streams[i];
        if(stream->codecpar->codec_id!=id)continue;
        AVCodecContext *ctx=avcodec_alloc_context3(codec);
        if(!ctx)return NULL;
        ctx->pkt_timebase=stream->time_base;
        ctx->max_pixels=1920*1088;
        ctx->thread_count=1;
        if(avcodec_parameters_to_context(ctx,stream->codecpar)>=0 &&
           avcodec_open2(ctx,codec,NULL)>=0) {
            *index=(int)i;
            return ctx;
        }
        avcodec_free_context(&ctx);
    }
    return NULL;
}

EMSCRIPTEN_KEEPALIVE int sfd_open(int slot,int size,int with_audio) {
    Movie *s=movie(slot);
    if(!s)return 0;
    sfd_close(slot);
    if(size<32)return 0;
    s->length=size;
    av_log_set_level(AV_LOG_ERROR);
    unsigned char *buffer=av_malloc(131072);
    if(!buffer)return 0;
    s->io=avio_alloc_context(buffer,131072,0,s,read_bytes,NULL,seek_bytes);
    if(!s->io){av_free(buffer);return 0;}
    s->format=avformat_alloc_context();
    s->packet=av_packet_alloc();
    s->frame=av_frame_alloc();
    if(!s->format || !s->packet || !s->frame)goto error;
    s->format->pb=s->io;
    s->format->flags|=AVFMT_FLAG_CUSTOM_IO;
    s->format->probesize=2*1024*1024;
    s->format->max_analyze_duration=2*AV_TIME_BASE;
    if(avformat_open_input(&s->format,"local.sfd",av_find_input_format("mpeg"),NULL)<0 ||
       avformat_find_stream_info(s->format,NULL)<0)goto error;
    s->video=open_stream(s,AV_CODEC_ID_MPEG1VIDEO,&s->vi);
    if(!s->video)goto error;
    s->width=s->video->width;s->height=s->video->height;
    if(s->width<=0 || s->height<=0 || s->width>1920 || s->height>1080 || (s->width|s->height)&1)goto error;
    s->yuv=av_malloc(s->width*s->height*3/2);
    if(!s->yuv)goto error;
    // These SFDs signal a 50/59.94 Hz clock for 25/29.97 pictures per
    // second. Use picture duration when an MPEG timestamp is absent.
    AVStream *stream=s->format->streams[s->vi];
    AVRational fps=stream->avg_frame_rate;
    if(fps.num<=0 || fps.den<=0)fps=av_guess_frame_rate(s->format,stream,NULL);
    s->step=fps.num>0 && fps.den>0?av_q2d(av_inv_q(fps)):1.0/30;
    if(s->step<1.0/120 || s->step>1.0/5)s->step=1.0/30;
    if(with_audio)s->audio=open_stream(s,AV_CODEC_ID_ADPCM_ADX,&s->ai);
    return s->width | (s->height<<16);
error:
    sfd_close(slot);
    return 0;
}

static void flush_audio(Movie *s) {
    if(s->pcm_frames)sfd_pcm(s->slot,s->pcm,s->pcm_frames,s->rate);
    s->pcm_frames=0;
}
static void queue_audio(Movie *s) {
    if(s->frame->format!=AV_SAMPLE_FMT_S16P || s->frame->ch_layout.nb_channels<1 ||
       s->frame->sample_rate<8000 || s->frame->sample_rate>96000)return;
    if(s->rate!=s->frame->sample_rate)flush_audio(s);
    s->rate=s->frame->sample_rate;
    const int16_t *l=(const int16_t *)s->frame->extended_data[0];
    const int16_t *r=s->frame->ch_layout.nb_channels>1?(const int16_t *)s->frame->extended_data[1]:l;
    for(int i=0;i<s->frame->nb_samples;++i){
        s->pcm[2*s->pcm_frames]=l[i];
        s->pcm[2*s->pcm_frames+1]=r[i];
        if(++s->pcm_frames==2048)flush_audio(s);
    }
}
EMSCRIPTEN_KEEPALIVE uint8_t *sfd_yuv(int slot) { Movie *s=movie(slot);return s?s->yuv:NULL; }

// Returns the next presentation time in seconds. A negative result ends the current
// stream. Drain buffered B-frames and the last block of audio before EOF.
EMSCRIPTEN_KEEPALIVE double sfd_next(int slot) {
    Movie *s=movie(slot);
    if(!s)return -2;
    while(s->video){
        if(s->drain>=0){
            AVCodecContext *codec=s->drain==s->vi?s->video:s->audio;
            int result=avcodec_receive_frame(codec,s->frame);
            if(result<0){s->drain=-1;continue;}
            if(s->drain==s->ai){queue_audio(s);av_frame_unref(s->frame);continue;}
            if(s->frame->width!=s->width || s->frame->height!=s->height || s->frame->format!=AV_PIX_FMT_YUV420P)
                return -2;
            if(av_image_copy_to_buffer(s->yuv,s->width*s->height*3/2,(const uint8_t* const*)s->frame->data,
                s->frame->linesize,s->frame->format,s->width,s->height,1)<0)return -2;
            double t=s->next_time;
            if(s->frame->best_effort_timestamp!=AV_NOPTS_VALUE){
                double pts=s->frame->best_effort_timestamp*av_q2d(s->format->streams[s->vi]->time_base);
                if(!isfinite(s->video_origin))s->video_origin=pts-s->next_time;
                double actual=pts-s->video_origin;
                if(actual>=s->next_time-s->step*.6 && actual<s->next_time+1.0)t=actual;
            }
            // A small timestamp rounding error at the first frame must
            // never be confused with the decoder's negative EOF sentinel.
            if(t<0)t=0;
            s->next_time=t+s->step;
            av_frame_unref(s->frame);
            return t;
        }
        if(!s->flushing && av_read_frame(s->format,s->packet)>=0){
            int i=s->packet->stream_index;
            AVCodecContext *ctx=i==s->vi?s->video:i==s->ai?s->audio:NULL;
            if(ctx && avcodec_send_packet(ctx,s->packet)>=0)s->drain=i;
            av_packet_unref(s->packet);
        }else if(!s->flushing){
            s->flushing=1;
            if(s->audio && avcodec_send_packet(s->audio,NULL)>=0)s->drain=s->ai;
        }else if(s->flushing==1){
            s->flushing=2;
            if(avcodec_send_packet(s->video,NULL)>=0)s->drain=s->vi;
        }else break;
    }
    flush_audio(s);
    return -1;
}
