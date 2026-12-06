#include "net_common.h"

#define MAX_PACKET 65536
#define CACHE_SIZE 65536
#define GENERIC_IDLE_US 1500000
#define TFTP_IDLE_US 8000000

typedef struct {
    uint64_t up, down, rt_sum, rt_min, rt_max, jit_sum;
    unsigned req, resp, rt_n, jit_n, resent;
} Stats;
static Stats sec, all;
static struct {
    int active, tftp, waiting, retransmitted, expected_op, expected_block;
    int final_seen, final_block, last_up_len, last_down_len, have_prev;
    uint8_t last_up[CACHE_SIZE], last_down[CACHE_SIZE];
    char name[128], dir[10];
    struct sockaddr_in client;
    uint64_t start, last, request_us, prev_rt, data;
    Stats stats;
} ses;
static SOCKET s;
static struct sockaddr_in server, window;
static unsigned session_id;
static uint64_t completed_until;

static int opcode(const uint8_t *p, int n) { return n >= 2 && p[0] == 0 ? p[1] : 0; }
static int blockno(const uint8_t *p) { return p[2] * 256 + p[3]; }
static int is_request(const uint8_t *p, int n) {
    int op = opcode(p,n); if (op != 1 && op != 2) return 0;
    const uint8_t *z = n > 2 ? memchr(p+2,0,(size_t)n-2) : NULL;
    if (!z || z == p+2 || z+1 >= p+n) return 0;
    return memchr(z+1,0,(size_t)(p+n-z-1)) != NULL;
}
static int repeated(uint8_t *last, int *len, const uint8_t *p, int n) {
    int same = *len == n && n > 0 && !memcmp(last,p,(size_t)n);
    memcpy(last,p,(size_t)n); *len = n; return same;
}
static void response(uint64_t rt) {
    Stats *sets[] = {&sec,&all,&ses.stats};
    for (int i=0;i<3;i++) {
        Stats *a=sets[i];
        if (!a->rt_n || rt<a->rt_min) a->rt_min=rt;
        if (rt>a->rt_max) a->rt_max=rt;
        a->rt_sum+=rt; a->rt_n++;
        if (ses.have_prev) { a->jit_sum+=rt>ses.prev_rt?rt-ses.prev_rt:ses.prev_rt-rt; a->jit_n++; }
    }
    ses.prev_rt=rt; ses.have_prev=1;
}
static int forward(const uint8_t *p,int n,const struct sockaddr_in *to) {
    if (sendto(s,(const char *)p,n,0,(const struct sockaddr *)to,sizeof *to) != n) {
        fprintf(stderr,"sendto() failed\n"); return 0;
    }
    return 1;
}
static void event(const char *ev,const char *status) {
    Stats *a=&ses.stats; char line[1400];
    double dt=(ses.last-ses.start)/1e6;
    uint64_t size=ses.tftp?ses.data:a->up+a->down;
    snprintf(line,sizeof line,
      "{\"ev\":\"%s\",\"session_id\":%u,\"name\":\"%s\",\"dir\":\"%s\",\"status\":\"%s\","
      "\"client\":\"%s:%u\",\"size\":%llu,\"secs\":%.6f,\"up\":%llu,\"down\":%llu,"
      "\"req\":%u,\"resp\":%u,\"resent\":%u,\"rt_n\":%u,\"jit_n\":%u,"
      "\"rt_ms\":%.6f,\"jitter_ms\":%.6f,\"mbps\":%.6f}",
      ev,session_id,ses.name,ses.dir,status,inet_ntoa(ses.client.sin_addr),ntohs(ses.client.sin_port),
      (unsigned long long)size,dt,(unsigned long long)a->up,(unsigned long long)a->down,
      a->req,a->resp,a->resent,a->rt_n,a->jit_n,a->rt_n?a->rt_sum/1000.0/a->rt_n:0,
      a->jit_n?a->jit_sum/1000.0/a->jit_n:0,dt>0?size*8/dt/1e6:0);
    forward((const uint8_t *)line,(int)strlen(line),&window);
    printf("%s %s '%s' (%s)\n",ev,ses.dir,ses.name,status); fflush(stdout);
}
static void finish(const char *status) { event("done",status); if(!strcmp(status,"complete"))completed_until=now_us()+10000000; ses.active=0; ses.waiting=0; }
static void start(uint64_t t,const uint8_t *p,int n,const struct sockaddr_in *peer) {
    memset(&ses,0,sizeof ses); completed_until=0; session_id++;
    ses.active=1; ses.client=*peer; ses.start=ses.last=t;
    ses.tftp=is_request(p,n);
    if (ses.tftp) {
        const char *name=(const char *)p+2,*base=name;
        for (const char *c=name;*c;c++) if (*c=='/' || *c==92 || *c==':') base=c+1;
        for (int i=0;base[i] && i<127;i++) {
            unsigned char c=(unsigned char)base[i];
            ses.name[i]=(c=='"' || c==92 || c<32 || c>126)?'_':(char)c;
        }
        strcpy(ses.dir,p[1]==2?"upload":"download");
    } else { strcpy(ses.name,"UDP traffic"); strcpy(ses.dir,"-"); }
    event("start","active");
}
static void tick(uint64_t elapsed) {
    char line[1800]; double dt=elapsed/1e6;
    snprintf(line,sizeof line,
      "{\"ev\":\"tick\",\"session_id\":%u,\"interval_s\":%.6f,\"file\":\"%s\",\"dir\":\"%s\","
      "\"file_bytes\":%llu,\"client\":\"%s:%u\",\"up\":%llu,\"down\":%llu,\"req\":%u,\"resp\":%u,"
      "\"resent\":%u,\"rt_n\":%u,\"jit_n\":%u,\"rt_ms\":%.6f,\"rt_min_ms\":%.6f,\"rt_max_ms\":%.6f,\"jitter_ms\":%.6f,"
      "\"all_up\":%llu,\"all_down\":%llu,\"all_req\":%u,\"all_resp\":%u,\"all_resent\":%u,"
      "\"all_rt_ms\":%.6f,\"all_rt_min_ms\":%.6f,\"all_rt_max_ms\":%.6f,\"all_jitter_ms\":%.6f}",
      session_id,dt,ses.active?ses.name:"",ses.active?ses.dir:"",(unsigned long long)ses.data,
      inet_ntoa(ses.client.sin_addr),ntohs(ses.client.sin_port),(unsigned long long)sec.up,(unsigned long long)sec.down,
      sec.req,sec.resp,sec.resent,sec.rt_n,sec.jit_n,sec.rt_n?sec.rt_sum/1000.0/sec.rt_n:0,
      sec.rt_min/1000.0,sec.rt_max/1000.0,sec.jit_n?sec.jit_sum/1000.0/sec.jit_n:0,
      (unsigned long long)all.up,(unsigned long long)all.down,all.req,all.resp,all.resent,
      all.rt_n?all.rt_sum/1000.0/all.rt_n:0,all.rt_min/1000.0,all.rt_max/1000.0,
      all.jit_n?all.jit_sum/1000.0/all.jit_n:0);
    forward((const uint8_t *)line,(int)strlen(line),&window); memset(&sec,0,sizeof sec);
}
int main(int argc,char **argv) {
    int listen_port=argc>=4?parse_port(argv[1]):-1,server_port=argc>=4?parse_port(argv[3]):-1;
    int telemetry_port=argc==5?parse_port(argv[4]):5006;
    if ((argc!=4 && argc!=5) || listen_port<0 || server_port<0 || telemetry_port<0) {
        fprintf(stderr,"usage: network_measurements <listen port> <server IPv4> <server port> [telemetry port]\n"); return 1;
    }
    if (!net_init()) return 1;
    server.sin_family=AF_INET; server.sin_port=htons((uint16_t)server_port);
    if (inet_pton(AF_INET,argv[2],&server.sin_addr)!=1) { fprintf(stderr,"invalid server IPv4\n"); return 1; }
    window.sin_family=AF_INET; window.sin_port=htons((uint16_t)telemetry_port); window.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    s=open_udp(listen_port);
    printf("Network Measurements: UDP %d -> %s:%d\n",listen_port,argv[2],server_port); fflush(stdout);
    static uint8_t buf[MAX_PACKET]; uint64_t last_report=now_us();
    for (;;) {
        fd_set set; FD_ZERO(&set); FD_SET(s,&set); struct timeval tv={0,100000};
        int ready=select((int)s+1,&set,NULL,NULL,&tv);
        if (ready<0) { fprintf(stderr,"select() failed\n"); return 1; }
        if (ready>0) {
            struct sockaddr_in from={0}; socklen_t len=sizeof from;
            int n=(int)recvfrom(s,(char *)buf,sizeof buf,0,(struct sockaddr *)&from,&len);
            uint64_t t=now_us(); if (n<0) continue;
            int from_server=same_peer(&from,&server),op=opcode(buf,n),again=0;
            if (!from_server) {
                if(!ses.active && t<completed_until && same_peer(&from,&ses.client) &&
                   n==ses.last_up_len && n>0 && !memcmp(buf,ses.last_up,(size_t)n)) {
                    forward(buf,n,&server);continue;
                }
                if (ses.active && !same_peer(&from,&ses.client)) {
                    /* One client at a time: do not redirect an active transfer. */
                    const uint8_t busy[]={0,5,0,0,'r','e','l','a','y',' ','b','u','s','y',0};
                    if (is_request(buf,n)) forward(busy,sizeof busy,&from);
                    continue;
                }
                int retry=ses.active && n==ses.last_up_len && n>0 && !memcmp(buf,ses.last_up,(size_t)n);
                if (!ses.active || (is_request(buf,n) && !retry)) {
                    if (ses.active) finish("incomplete");
                    start(t,buf,n,&from);
                }
                if (!forward(buf,n,&server)) { ses.last=t;finish("forward_error");continue; }
                again=repeated(ses.last_up,&ses.last_up_len,buf,n);
                Stats *sets[]={&sec,&all,&ses.stats};
                for(int i=0;i<3;i++){sets[i]->req++;sets[i]->up+=n;if(again)sets[i]->resent++;}
                ses.last=t;
                if(ses.tftp && op==3 && n>=4 && n<=516 && !again) ses.data+=n-4;
                if(ses.tftp && op==3 && n>=4 && n<516){ses.final_seen=1;ses.final_block=blockno(buf);}
                if(ses.tftp && op==4 && n==4 && ses.final_seen && blockno(buf)==ses.final_block){finish("complete");continue;}
                if(!again){int ambiguous=ses.waiting && !ses.tftp;ses.waiting=1;ses.retransmitted=ambiguous;ses.request_us=now_us();}
                else if(ses.waiting)ses.retransmitted=1;
                if(ses.tftp){
                    if(op==1){ses.expected_op=3;ses.expected_block=1;}
                    else if(op==2){ses.expected_op=4;ses.expected_block=0;}
                    else if(op==3 && n>=4){ses.expected_op=4;ses.expected_block=blockno(buf);}
                    else if(op==4 && n==4){ses.expected_op=3;ses.expected_block=(blockno(buf)+1)&65535;}
                }
            } else if(!ses.active && t<completed_until) {
                forward(buf,n,&ses.client);
            } else if(ses.active) {
                again=repeated(ses.last_down,&ses.last_down_len,buf,n);
                Stats *sets[]={&sec,&all,&ses.stats};
                for(int i=0;i<3;i++){sets[i]->resp++;sets[i]->down+=n;if(again)sets[i]->resent++;}
                ses.last=t;
                int matched=!ses.tftp || (n>=4 && op==ses.expected_op && blockno(buf)==ses.expected_block);
                if(ses.waiting && matched && !again){if(!ses.retransmitted)response(t-ses.request_us);ses.waiting=0;}
                if(ses.tftp && op==3 && n>=4 && n<=516 && !again)ses.data+=n-4;
                if(ses.tftp && op==3 && n>=4 && n<516){ses.final_seen=1;ses.final_block=blockno(buf);}
                if(!forward(buf,n,&ses.client)){finish("forward_error");continue;}
                if(ses.tftp && op==5){finish("protocol_error");continue;}
                if(ses.tftp && op==4 && n==4 && ses.final_seen && blockno(buf)==ses.final_block)finish("complete");
            }
        }
        uint64_t t=now_us();
        if(ses.active && t-ses.last>(ses.tftp?TFTP_IDLE_US:GENERIC_IDLE_US))finish(ses.tftp?"timeout":"idle");
        if(t-last_report>=1000000){tick(t-last_report);last_report=t;}
    }
}
