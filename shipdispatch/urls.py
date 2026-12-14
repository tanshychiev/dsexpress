from django.urls import path
from . import views, support
app_name='shipdispatch'
urlpatterns=[path('login/',views.shipper_login,name='login'),path('logout/',views.shipper_logout,name='logout'),path('',views.home,name='home'),path('action/',views.action,name='action'),path('control/',views.control_home,name='control'),path('control/assisted/',views.assisted_action,name='assisted'),path('control/<int:pk>/',views.control_detail,name='detail'),path('photo/<int:pk>/',views.photo,name='photo'),path('manifest.webmanifest',views.manifest,name='manifest')]
urlpatterns += [path('delivery/',views.delivery_list,name='delivery'),path('control/remarks/',support.staff_inbox,name='remarks'),path('proof/<int:pk>/',views.delivery_photo,name='proof')]

urlpatterns += [path('support/',support.inbox,name='support'),path('support/counts/',support.counts,name='support_counts'),path('support/case/<int:pk>/',support.thread,name='support_thread'),path('support/voice/<int:pk>/',support.voice,name='support_voice')]

urlpatterns += [path('support/order/<int:pk>/',support.order_case,name='support_order')]

urlpatterns += [path('report/',support.report_picker,name='report_picker')]

urlpatterns += [path('support/image/<int:pk>/',support.chat_image,name='support_image')]
urlpatterns += [path('support/case/<int:pk>/resolve/',support.quick_resolve,name='support_quick_resolve')]
