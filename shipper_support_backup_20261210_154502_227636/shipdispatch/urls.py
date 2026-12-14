from django.urls import path
from . import views
app_name='shipdispatch'
urlpatterns=[path('login/',views.shipper_login,name='login'),path('logout/',views.shipper_logout,name='logout'),path('',views.home,name='home'),path('action/',views.action,name='action'),path('control/',views.control_home,name='control'),path('control/assisted/',views.assisted_action,name='assisted'),path('control/<int:pk>/',views.control_detail,name='detail'),path('photo/<int:pk>/',views.photo,name='photo'),path('manifest.webmanifest',views.manifest,name='manifest')]
urlpatterns += [path('delivery/',views.delivery_list,name='delivery'),path('control/remarks/',views.remark_queue,name='remarks'),path('proof/<int:pk>/',views.delivery_photo,name='proof')]
